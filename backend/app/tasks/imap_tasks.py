from typing import Any

from app.celery_app import celery_app
from app.services.imap_trigger import poll_imap_once

TASK_NAME = "app.tasks.imap_tasks.poll_imap_inbox"


@celery_app.task(name=TASK_NAME)
def poll_imap_inbox() -> dict[str, Any]:
    return poll_imap_once()
