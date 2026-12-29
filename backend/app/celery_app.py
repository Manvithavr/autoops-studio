from celery import Celery

from app.config import settings

celery_app = Celery(
    "bpa_platform",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.tasks.workflow_tasks", "app.tasks.imap_tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    beat_schedule={
        "poll-imap-inbox": {
            "task": "app.tasks.imap_tasks.poll_imap_inbox",
            "schedule": float(max(settings.imap_poll_interval_seconds, 5)),
        },
    },
)
