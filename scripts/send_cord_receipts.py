"""Read labelled fields from CORD receipt annotations and send them to a webhook.

Supports standard CORD JSON layouts without extra dependencies:
  - CORD v1 annotation JSON files containing `valid_line` word groups
  - CORD v2 JSON / JSONL records containing `gt_parse` (or a `ground_truth` JSON string)
  - Optional Parquet files (if `pyarrow` is installed)

Usage:
    # Preview extracted payloads without sending HTTP requests
    python scripts/send_cord_receipts.py --data-dir data --limit 3 --dry-run

    # Send 5 receipts to a workflow webhook
    python scripts/send_cord_receipts.py --data-dir data --workflow-id <UUID> --limit 5
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import sys
from typing import Any
import urllib.error
import urllib.request

_AMOUNT_CLEAN_RE = re.compile(r"[^\d,.\-]")


def _parse_amount(raw: Any) -> float | None:
    """Best-effort numeric parser for receipt prices (preserves raw text separately)."""
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw)
    if not isinstance(raw, str):
        return None

    cleaned = _AMOUNT_CLEAN_RE.sub("", raw.strip())
    if not cleaned or cleaned in {"-", ".", ","}:
        return None

    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        parts = cleaned.split(",")
        if all(len(p) == 3 for p in parts[1:]):
            cleaned = "".join(parts)
        elif len(parts) == 2:
            cleaned = cleaned.replace(",", ".")
        else:
            cleaned = "".join(parts)
    elif "." in cleaned:
        parts = cleaned.split(".")
        if len(parts) > 2 and all(len(p) == 3 for p in parts[1:]):
            cleaned = "".join(parts)

    try:
        return float(cleaned)
    except ValueError:
        return None


def _parse_valid_line(valid_line: list[dict[str, Any]]) -> dict[str, Any]:
    """Reconstruct nested labelled fields from CORD v1 `valid_line` entries."""
    grouped: dict[str, dict[int, list[str]]] = defaultdict(lambda: defaultdict(list))

    for entry in valid_line:
        if not isinstance(entry, dict):
            continue
        category = entry.get("category")
        if not isinstance(category, str) or not category:
            continue
        group_id = entry.get("group_id", 0)
        if not isinstance(group_id, int):
            group_id = 0
        words = entry.get("words") or []
        text = " ".join(
            str(w.get("text", "")).strip()
            for w in words
            if isinstance(w, dict) and str(w.get("text", "")).strip()
        ).strip()
        if text:
            grouped[category][group_id].append(text)

    fields: dict[str, Any] = {}
    menu_by_group: dict[int, dict[str, str]] = defaultdict(dict)

    for category, by_group in grouped.items():
        if "." in category:
            section, field_name = category.split(".", 1)
        else:
            section, field_name = category, "value"

        if section in {"menu", "void_menu"}:
            for gid, texts in sorted(by_group.items()):
                joined = " ".join(texts)
                if section == "menu":
                    menu_by_group[gid][field_name] = joined
                else:
                    fields.setdefault(section, []).append({field_name: joined})
        else:
            all_texts = [t for _, texts in sorted(by_group.items()) for t in texts]
            value = all_texts[0] if len(all_texts) == 1 else " ".join(all_texts)
            section_dict = fields.setdefault(section, {})
            if isinstance(section_dict, dict):
                section_dict[field_name] = value

    if menu_by_group:
        fields["menu"] = [menu_by_group[gid] for gid in sorted(menu_by_group)]

    return fields


def _extract_gt_parse(record: dict[str, Any]) -> dict[str, Any] | None:
    """Extract `gt_parse` from CORD v2 dict/JSON-string records or `valid_line`."""
    if isinstance(record.get("gt_parse"), dict):
        return record["gt_parse"]

    ground_truth = record.get("ground_truth")
    if isinstance(ground_truth, str):
        try:
            parsed_gt = json.loads(ground_truth)
        except json.JSONDecodeError:
            return None
        if isinstance(parsed_gt, dict):
            return _extract_gt_parse(parsed_gt)
    elif isinstance(ground_truth, dict):
        return _extract_gt_parse(ground_truth)

    if isinstance(record.get("valid_line"), list):
        return _parse_valid_line(record["valid_line"])

    return None


def _normalize_menu_items(raw_menu: Any) -> list[dict[str, Any]]:
    if isinstance(raw_menu, dict):
        raw_items = [raw_menu]
    elif isinstance(raw_menu, list):
        raw_items = [item for item in raw_menu if isinstance(item, dict)]
    else:
        return []

    items: list[dict[str, Any]] = []
    for entry in raw_items:
        price_raw = entry.get("price")
        unit_price_raw = entry.get("unitprice")
        items.append(
            {
                "name": entry.get("nm"),
                "count": entry.get("cnt"),
                "price_raw": price_raw,
                "price": _parse_amount(price_raw),
                "unit_price_raw": unit_price_raw,
                "unit_price": _parse_amount(unit_price_raw),
            }
        )
    return items


def _build_event_payload(
    *,
    receipt_id: str,
    source: str,
    fields: dict[str, Any],
) -> dict[str, Any]:
    total_section = fields.get("total") if isinstance(fields.get("total"), dict) else {}
    sub_section = (
        fields.get("sub_total") if isinstance(fields.get("sub_total"), dict) else {}
    )

    total_raw = total_section.get("total_price")
    subtotal_raw = sub_section.get("subtotal_price")
    tax_raw = sub_section.get("tax_price")
    items = _normalize_menu_items(fields.get("menu"))
    total_val = _parse_amount(total_raw)
    subtotal_val = _parse_amount(subtotal_raw)
    tax_val = _parse_amount(tax_raw)

    return {
        "receipt_id": receipt_id,
        "source": source,
        "total": total_val,
        "subtotal": subtotal_val,
        "tax": tax_val,
        "total_price": total_val,
        "total_price_raw": total_raw,
        "subtotal_price": subtotal_val,
        "subtotal_price_raw": subtotal_raw,
        "tax_price": tax_val,
        "tax_price_raw": tax_raw,
        "item_count": len(items),
        "items": items,
        "fields": fields,
        "fields_json": json.dumps(fields, ensure_ascii=False),
    }


def _iter_receipt_events(data_dir: Path, limit: int) -> list[dict[str, Any]]:
    if not data_dir.exists() or not data_dir.is_dir():
        raise FileNotFoundError(f"Dataset directory not found: {data_dir}")

    events: list[dict[str, Any]] = []

    json_files = sorted(data_dir.rglob("*.json"))
    for path in json_files:
        if len(events) >= limit:
            return events
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"Skipping unreadable JSON {path}: {exc}", file=sys.stderr)
            continue
        if not isinstance(data, dict):
            continue
        fields = _extract_gt_parse(data)
        if fields is None:
            continue
        rel = path.relative_to(data_dir).as_posix()
        events.append(
            _build_event_payload(
                receipt_id=path.stem,
                source=rel,
                fields=fields,
            )
        )

    if len(events) >= limit:
        return events

    jsonl_files = sorted(data_dir.rglob("*.jsonl"))
    for path in jsonl_files:
        rel = path.relative_to(data_dir).as_posix()
        with path.open(encoding="utf-8") as fh:
            for line_no, line in enumerate(fh, start=1):
                if len(events) >= limit:
                    return events
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(data, dict):
                    continue
                fields = _extract_gt_parse(data)
                if fields is None:
                    continue
                events.append(
                    _build_event_payload(
                        receipt_id=f"{path.stem}_{line_no}",
                        source=f"{rel}:{line_no}",
                        fields=fields,
                    )
                )

    if len(events) >= limit:
        return events

    parquet_files = sorted(data_dir.rglob("*.parquet"))
    if parquet_files:
        try:
            import pyarrow.parquet as pq  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "Found .parquet files in data directory, but 'pyarrow' is not installed. "
                "Install it with `pip install pyarrow` and re-run."
            ) from exc

        for path in parquet_files:
            rel = path.relative_to(data_dir).as_posix()
            table = pq.read_table(path)
            if "ground_truth" not in table.column_names:
                continue
            gt_values = table["ground_truth"].to_pylist()
            for idx, gt_val in enumerate(gt_values):
                if len(events) >= limit:
                    return events
                fields = _extract_gt_parse({"ground_truth": gt_val})
                if fields is None:
                    continue
                events.append(
                    _build_event_payload(
                        receipt_id=f"{path.stem}_{idx}",
                        source=f"{rel}:{idx}",
                        fields=fields,
                    )
                )

    return events


def _post_webhook(
    *,
    api_url: str,
    workflow_id: str,
    payload: dict[str, Any],
    timeout: int,
) -> tuple[int, dict[str, Any]]:
    url = f"{api_url.rstrip('/')}/webhooks/{workflow_id}"
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Webhook returned HTTP {exc.code}: {detail}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Read labelled CORD receipt fields and send them to a BPA workflow webhook."
    )
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--api-url", default="http://localhost:8000")
    parser.add_argument("--workflow-id", default=None)
    parser.add_argument(
        "-n",
        "--limit",
        "--count",
        dest="limit",
        type=int,
        default=5,
        help="Number of receipts to read and send (default: 5).",
    )
    parser.add_argument("--timeout", type=int, default=10)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print extracted webhook payloads without sending HTTP requests.",
    )
    args = parser.parse_args()

    if args.limit < 1:
        print("Error: --limit must be >= 1.", file=sys.stderr)
        return 2
    if not args.dry_run and not args.workflow_id:
        print("Error: --workflow-id is required unless --dry-run is set.", file=sys.stderr)
        return 2

    try:
        events = _iter_receipt_events(args.data_dir, args.limit)
    except Exception as exc:
        print(f"Error reading CORD dataset: {exc}", file=sys.stderr)
        return 1

    if not events:
        print(
            f"No labelled CORD receipt records found under '{args.data_dir}'.",
            file=sys.stderr,
        )
        return 1

    print(f"Extracted {len(events)} receipt(s) from '{args.data_dir}'.")
    for idx, event in enumerate(events, start=1):
        if args.dry_run:
            print(f"\n--- Receipt {idx}: {event['receipt_id']} ({event['source']}) ---")
            print(json.dumps(event, indent=2, ensure_ascii=False))
            continue

        try:
            status, response = _post_webhook(
                api_url=args.api_url,
                workflow_id=args.workflow_id,
                payload=event,
                timeout=args.timeout,
            )
            print(
                f"[{idx}/{len(events)}] {event['receipt_id']} -> HTTP {status} "
                f"run_id={response.get('run_id')} task_id={response.get('task_id')}"
            )
        except Exception as exc:
            print(f"[{idx}/{len(events)}] {event['receipt_id']} -> FAILED: {exc}", file=sys.stderr)
            return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
