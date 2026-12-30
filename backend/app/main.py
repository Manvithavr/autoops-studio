import redis
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.db import check_database
from app.routers.approvals import router as approvals_router
from app.routers.audit import router as audit_router
from app.routers.auth import router as auth_router
from app.routers.dead_letters import router as dead_letters_router
from app.routers.runs import router as runs_router
from app.routers.triggers import router as triggers_router
from app.routers.webhooks import router as webhooks_router
from app.routers.workflows import router as workflows_router

app = FastAPI(title="BPA Platform API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(workflows_router)
app.include_router(webhooks_router)
app.include_router(triggers_router)
app.include_router(runs_router)
app.include_router(approvals_router)
app.include_router(dead_letters_router)
app.include_router(audit_router)


def check_redis() -> bool:
    try:
        client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2)
        return bool(client.ping())
    except Exception:
        return False


@app.get("/health")
def health_check():
    db_ok = check_database()
    redis_ok = check_redis()
    healthy = db_ok and redis_ok

    payload = {
        "status": "ok" if healthy else "degraded",
        "database": "ok" if db_ok else "error",
        "redis": "ok" if redis_ok else "error",
    }
    return JSONResponse(content=payload, status_code=200 if healthy else 503)
