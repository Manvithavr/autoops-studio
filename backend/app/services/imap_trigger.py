from email import message_from_bytes
from email.header import decode_header, make_header
from email.message import Message
import hashlib
import imaplib
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.db import SessionLocal
from app.models.entities import ProcessedEmail, Run, RunStatus, Workflow
from app.services.audit import append_audit_log
from app.tasks.workflow_tasks import process_workflow_run


def decode_mime_header(raw_value: str | None) -> str:
    if not raw_value:
        return ""
    try:
        return str(make_header(decode_header(raw_value))).strip()
    except Exception:
        return str(raw_value).strip()


def extract_body_text(msg: Message) -> str:
    if msg.is_multipart():
        html_fallback = ""
        for part in msg.walk():
            disposition = str(part.get("Content-Disposition") or "").lower()
            if "attachment" in disposition:
                continue
            content_type = part.get_content_type()
            payload = part.get_payload(decode=True)
            if payload is None:
                continue
            charset = part.get_content_charset() or "utf-8"
            decoded = payload.decode(charset, errors="replace")
            if content_type == "text/plain":
                return decoded.strip()
            if content_type == "text/html" and not html_fallback:
                html_fallback = decoded.strip()
        return html_fallback

    payload = msg.get_payload(decode=True)
    if payload is None:
        return ""
    charset = msg.get_content_charset() or "utf-8"
    return payload.decode(charset, errors="replace").strip()


def build_message_key(
    *,
    message_id: str,
    mailbox: str,
    uid: str,
    sender: str,
    subject: str,
    date_header: str,
) -> str:
    normalized = message_id.strip()
    if normalized:
        if len(normalized) <= 255:
            return normalized
        return f"sha256:{hashlib.sha256(normalized.encode('utf-8')).hexdigest()}"
    raw = f"{mailbox}:{uid}:{sender}:{subject}:{date_header}"
    return f"sha256:{hashlib.sha256(raw.encode('utf-8')).hexdigest()}"


def email_matches_trigger(email_data: dict[str, Any], trigger: dict[str, Any]) -> bool:
    subject_filter = trigger.get("subject_contains")
    if isinstance(subject_filter, str) and subject_filter.strip():
        if subject_filter.strip().lower() not in email_data.get("subject", "").lower():
            return False

    from_filter = trigger.get("from_contains")
    if isinstance(from_filter, str) and from_filter.strip():
        if from_filter.strip().lower() not in email_data.get("from", "").lower():
            return False

    return True


def parse_imap_message(
    raw_bytes: bytes,
    *,
    uid: str,
    mailbox: str,
) -> dict[str, Any]:
    msg = message_from_bytes(raw_bytes)
    message_id = decode_mime_header(msg.get("Message-ID"))
    sender = decode_mime_header(msg.get("From"))
    recipient = decode_mime_header(msg.get("To"))
    subject = decode_mime_header(msg.get("Subject"))
    date_header = decode_mime_header(msg.get("Date"))
    body_text = extract_body_text(msg)
    message_key = build_message_key(
        message_id=message_id,
        mailbox=mailbox,
        uid=uid,
        sender=sender,
        subject=subject,
        date_header=date_header,
    )
    return {
        "message_key": message_key,
        "message_id": message_id or None,
        "uid": uid,
        "mailbox": mailbox,
        "from": sender,
        "to": recipient,
        "subject": subject,
        "date": date_header,
        "body": body_text,
    }


def _open_imap_client():
    if settings.imap_use_ssl:
        client = imaplib.IMAP4_SSL(
            settings.imap_host, settings.imap_port, timeout=settings.imap_timeout
        )
    else:
        client = imaplib.IMAP4(
            settings.imap_host, settings.imap_port, timeout=settings.imap_timeout
        )
    client.login(settings.imap_username, settings.imap_password)
    return client


def poll_imap_once() -> dict[str, Any]:
    """Poll the configured IMAP mailbox once and trigger matching workflows."""
    if not settings.imap_host:
        return {
            "status": "skipped",
            "reason": "IMAP_HOST is not configured",
            "emails_checked": 0,
            "runs_created": 0,
            "duplicates_skipped": 0,
        }

    db = SessionLocal()
    try:
        active_workflows = db.scalars(
            select(Workflow).where(Workflow.is_active.is_(True))
        ).all()
        imap_workflows = [
            wf
            for wf in active_workflows
            if isinstance((wf.definition or {}).get("trigger"), dict)
            and (wf.definition or {}).get("trigger", {}).get("type") == "imap"
        ]
        if not imap_workflows:
            return {
                "status": "skipped",
                "reason": "No active workflows with trigger.type == 'imap'",
                "emails_checked": 0,
                "runs_created": 0,
                "duplicates_skipped": 0,
            }

        emails_checked = 0
        runs_created = 0
        duplicates_skipped = 0
        triggered_run_ids: list[str] = []

        client = _open_imap_client()
        try:
            status, _ = client.select(settings.imap_mailbox)
            if status != "OK":
                raise RuntimeError(f"Failed to select IMAP mailbox {settings.imap_mailbox!r}.")

            status, search_data = client.uid("search", None, settings.imap_search_criteria)
            if status != "OK":
                raise RuntimeError("IMAP UID SEARCH failed.")

            uids = (
                search_data[0].decode("utf-8").split()
                if search_data and search_data[0]
                else []
            )

            for uid in uids:
                # BODY.PEEK[] fetches without flipping \Seen before DB commit succeeds
                fetch_status, msg_data = client.uid("fetch", uid, "(BODY.PEEK[])")
                if fetch_status != "OK" or not msg_data:
                    continue

                raw_bytes = None
                for item in msg_data:
                    if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], bytes):
                        raw_bytes = item[1]
                        break
                if raw_bytes is None:
                    continue

                emails_checked += 1
                email_data = parse_imap_message(
                    raw_bytes, uid=uid, mailbox=settings.imap_mailbox
                )
                matched_any = False

                for wf in imap_workflows:
                    trigger_cfg = (wf.definition or {}).get("trigger", {})
                    if not email_matches_trigger(email_data, trigger_cfg):
                        continue
                    matched_any = True

                    try:
                        run = Run(
                            workflow_id=wf.id,
                            status=RunStatus.PENDING,
                            trigger_type="imap",
                            input_payload=email_data,
                        )
                        db.add(run)
                        db.flush()

                        dedup = ProcessedEmail(
                            workflow_id=wf.id,
                            message_key=email_data["message_key"],
                            uid=uid,
                            mailbox=settings.imap_mailbox,
                            subject=email_data["subject"][:512] if email_data["subject"] else None,
                            sender=email_data["from"][:255] if email_data["from"] else None,
                            run_id=run.id,
                        )
                        db.add(dedup)

                        append_audit_log(
                            db,
                            entity_type="run",
                            entity_id=run.id,
                            action="run.triggered",
                            actor="imap_trigger",
                            details={
                                "workflow_id": str(wf.id),
                                "workflow_name": wf.name,
                                "workflow_version": wf.version,
                                "message_key": email_data["message_key"],
                                "subject": email_data["subject"],
                                "from": email_data["from"],
                            },
                        )
                        db.commit()
                    except IntegrityError:
                        db.rollback()
                        duplicates_skipped += 1
                        continue

                    process_workflow_run.delay(str(run.id))
                    runs_created += 1
                    triggered_run_ids.append(str(run.id))

                if matched_any and settings.imap_mark_seen:
                    client.uid("store", uid, "+FLAGS", r"(\Seen)")
        finally:
            try:
                client.logout()
            except Exception:
                pass

        return {
            "status": "ok",
            "emails_checked": emails_checked,
            "runs_created": runs_created,
            "duplicates_skipped": duplicates_skipped,
            "run_ids": triggered_run_ids,
        }
    finally:
        db.close()
