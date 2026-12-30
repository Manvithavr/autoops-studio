# AutoOps Studio (BPA Platform)

Business process automation platform built with **FastAPI**, **Celery**, **Redis**, **PostgreSQL**, and **React (Vite)**.

## Features

- **Workflow Engine:** JSON-defined workflows with versioned `(name, version)` storage, webhook triggers (`POST /webhooks/{workflow_id}`), and Celery background execution.
- **Safe JSON Rule Engine:** Evaluates nested `all` / `any` / `not` condition trees and comparisons (`eq`, `ne`, `gt`, `gte`, `lt`, `lte`, `in`, `not_in`, `contains`, `starts_with`, `ends_with`, `exists`) without `eval()` or `exec()`. Every rule evaluation is recorded in the audit log.
- **Connector Framework:** Common `BaseConnector` interface with built-in actions for:
  - **Database** (`database`) — Parameterized SQL via SQLAlchemy.
  - **SMTP Email** (`smtp`) — Plain/HTML emails with TLS/SSL support.
  - **Google Sheets** (`google_sheets`) — Read, append, and update rows via service account.
- **Human Approval Steps:** Non-blocking `approval` steps pause the run (`waiting_approval`), free the Celery worker immediately, and email an expiring single-use link to a React Approve/Reject page (`/approvals/<token>`). Approving resumes from the next step; rejecting cancels the run. Concurrent clicks are guarded with `SELECT ... FOR UPDATE`.
- **Retries & Dead Letters:** Exponential backoff retries for temporary network/SMTP/DB/HTTP errors without repeating steps that already succeeded. Permanent errors and exhausted retries are written to `dead_letters`.
- **IMAP Email Trigger:** Polls an IMAP mailbox via Celery Beat (or `POST /triggers/imap/poll`) and deduplicates messages in PostgreSQL (`processed_emails`).
- **Tamper-Evident Audit Log:** Append-only SHA-256 hash-chained `audit_log` protected by PostgreSQL `BEFORE UPDATE OR DELETE` and `BEFORE TRUNCATE` triggers, with `GET /audit-log/verify` reporting the exact broken entry.
- **React Admin UI:** Clean admin pages for Workflows (JSON editor), Runs, Pending Approvals, Dead Letters, and Audit Log (with one-click hash-chain verification).
- **CORD Receipt Loader:** Standalone script (`scripts/send_cord_receipts.py`) supporting CORD v1 (`valid_line`), CORD v2 (`gt_parse`/`ground_truth`), and Parquet formats.

## Project Structure

```text
bpa-platform/
├── .env.example
├── .gitignore
├── docker-compose.yml
├── scripts/
│   └── send_cord_receipts.py
├── backend/
│   ├── Dockerfile
│   ├── pytest.ini
│   ├── requirements.txt
│   ├── alembic.ini
│   ├── alembic/versions/          # 0001 → 0005 migrations
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── db.py
│   │   ├── celery_app.py
│   │   ├── models/entities.py
│   │   ├── schemas/entities.py
│   │   ├── routers/               # workflows, webhooks, triggers, runs, approvals, dead_letters, audit
│   │   ├── services/              # audit, rules, approvals, retries, imap_trigger
│   │   ├── connectors/            # base, registry, database, smtp, google_sheets
│   │   └── tasks/                 # workflow_tasks, imap_tasks
│   └── tests/                     # 78 pytest unit tests
└── frontend/
    ├── Dockerfile
    ├── package.json
    ├── vite.config.js
    └── src/
        ├── App.jsx
        ├── ApprovalPage.jsx
        ├── api.js
        ├── styles.css
        ├── components/StatusBadge.jsx
        └── pages/                 # Workflows, Runs, Approvals, DeadLetters, AuditLog
```

## Quick Start

1. **Create `.env` from the template** (never commit `.env`):
   ```powershell
   Copy-Item .env.example .env
   ```

2. **Start all services** (`postgres`, `redis`, `backend`, `celery_worker`, `celery_beat`, `frontend`):
   ```powershell
   docker compose up --build -d
   ```

3. **Run database migrations:**
   ```powershell
   docker compose exec backend alembic upgrade head
   ```

4. **Optional local SMTP inbox (Mailpit) for testing approval emails:**
   ```powershell
   docker run -d --name mailpit --network bpa-platform_default -p 8025:8025 -p 1025:1025 axllent/mailpit
   ```
   Set in `.env`, then run `docker compose up -d celery_worker`:
   ```env
   SMTP_HOST=mailpit
   SMTP_PORT=1025
   SMTP_USERNAME=
   SMTP_PASSWORD=
   SMTP_FROM_EMAIL=noreply@example.com
   SMTP_USE_TLS=false
   SMTP_USE_SSL=false
   ```

## URLs

| Service | URL |
|---|---|
| Workflows (Admin UI) | `http://localhost:5173/workflows` |
| Runs | `http://localhost:5173/runs` |
| Pending Approvals | `http://localhost:5173/approvals` |
| Dead Letters | `http://localhost:5173/dead-letters` |
| Audit Log | `http://localhost:5173/audit-log` |
| One-time Approval Link | `http://localhost:5173/approvals/<token>` |
| FastAPI Docs (Swagger) | `http://localhost:8000/docs` |
| Health Check | `http://localhost:8000/health` |
| Mailpit Inbox (if enabled) | `http://localhost:8025` |

## API Endpoints

- `GET /health` — PostgreSQL + Redis connectivity check.
- `POST /workflows`, `GET /workflows` — Create and list workflows.
- `POST /webhooks/{workflow_id}` — Create a `pending` run and enqueue it in Celery (`202 Accepted`).
- `POST /triggers/imap/poll` — Manually poll the configured IMAP inbox once.
- `GET /runs`, `GET /runs/{run_id}` — List runs and inspect step details.
- `GET /approvals`, `GET /approvals/{token}`, `POST /approvals/{token}/decision` — List approvals and submit a one-time `approve` / `reject` decision.
- `GET /dead-letters` — List dead-lettered jobs (`run_id`, `resolved` filters).
- `GET /audit-log`, `GET /audit-log/verify` — Inspect hash-chained entries and verify integrity from sequence `1` to the latest entry.

## Sample Workflow JSON

```json
{
  "rules": [
    {
      "name": "large_amount",
      "condition": { "field": "total", "op": "gt", "value": 100000 }
    }
  ],
  "steps": [
    { "key": "validate_receipt", "type": "task" },
    {
      "key": "manager_approval",
      "type": "approval",
      "rule": "large_amount",
      "config": {
        "to": "manager@example.com",
        "subject": "Approval needed: total {{total}} {{currency}}",
        "body": "A receipt with total {{total}} {{currency}} requires your approval.",
        "expires_minutes": 60
      }
    },
    {
      "key": "query_active_workflows",
      "type": "database",
      "config": {
        "query": "SELECT name, version, is_active FROM workflows WHERE is_active = :active",
        "params": { "active": true },
        "max_rows": 10
      }
    }
  ]
}
```

Trigger it with PowerShell:

```powershell
Invoke-RestMethod -Method Post -Uri "http://localhost:8000/webhooks/<WORKFLOW_UUID>" -ContentType "application/json" -Body '{"total": 150000, "currency": "IDR"}' | ConvertTo-Json
```

## Google Sheets Setup

1. Create a project in Google Cloud Console and enable the **Google Sheets API**.
2. Create a **Service Account** and download its JSON key file into `secrets/` (ignored by Git).
3. Share the target Google Sheet with the service account's `client_email` as **Editor**.
4. Set `GOOGLE_SERVICE_ACCOUNT_FILE` (or `GOOGLE_SERVICE_ACCOUNT_JSON`) in `.env` and restart `celery_worker`.

## CORD Receipt Script

```powershell
# Preview extracted payloads
python scripts/send_cord_receipts.py --data-dir data --limit 3 --dry-run

# Send receipts to a workflow webhook
python scripts/send_cord_receipts.py --data-dir data --workflow-id <WORKFLOW_UUID> --limit 5
```

## Running Tests

```powershell
# Backend unit tests (pytest)
docker compose exec backend pytest -v

# Frontend production build check
docker compose exec frontend npm run build
```

Verify PostgreSQL immutability triggers block mutations on `audit_log`:

```powershell
docker compose exec postgres psql -U bpa_user -d bpa_db -c "UPDATE audit_log SET action = 'tampered' WHERE sequence = 1;"
docker compose exec postgres psql -U bpa_user -d bpa_db -c "DELETE FROM audit_log WHERE sequence = 1;"
docker compose exec postgres psql -U bpa_user -d bpa_db -c "TRUNCATE TABLE audit_log;"
```

## Security and Next Steps

### Already in Place

- **Expiring, single-use approval links:** Approval tokens are generated with `secrets.token_urlsafe(32)` and stored **only** as SHA-256 hashes (`approvals.token_hash`, unique constraint). Decision submission locks the row with `SELECT ... FOR UPDATE`, enforces `used_at` and `expires_at` (`409 Conflict` on reuse, `410 Gone` on expiry), never writes raw tokens or hashes to `audit_log`, and displays clear messages for used or expired links in the UI.
- **Secrets kept in `.env`:** SMTP, IMAP, Google Sheets, and database credentials are loaded via `pydantic-settings` from `.env` (template in `.env.example`). `.gitignore` excludes `.env`, `.env.*` (keeping `.env.example`), `data/`, `secrets/`, `*credentials*.json`, `*service-account*.json`, `*service_account*.json`, `__pycache__/`, `*.pyc`, `node_modules/`, `build/`, `dist/`, virtualenvs, `.pytest_cache/`, and `celerybeat-schedule*`.
- **Append-only hash-chained audit log:** Every workflow, rule, step, approval, retry, and failure event is chained with SHA-256 (`prev_hash` → `entry_hash`), serialized via PostgreSQL advisory lock, protected against `UPDATE`, `DELETE`, and `TRUNCATE` by database triggers (`0005_audit_log_immutability`), and verifiable end to end via `GET /audit-log/verify`.
- **Idempotent database inserts:** The `receipts` table enforces `UNIQUE (receipt_id)` (`0007_receipts_unique_receipt_id`) and receipt workflows use `INSERT ... ON CONFLICT (receipt_id) DO NOTHING`, so replaying the same receipt never creates duplicate rows.

### Planned Improvements

- **Authentication and role-based access control (RBAC):** Add user login/JWT auth so only **managers** can approve/reject requests and only **admins** can create or edit workflows.
- **Slack approvals:** Send interactive Approve/Reject buttons directly to Slack channels via the Slack API in addition to email links.
- **Drag-and-drop workflow builder:** Visual node editor on top of the existing JSON workflow definition schema.
- **OCR for receipt images:** Extract `vendor`, `date`, `subtotal`, `tax`, `total`, and line items automatically from uploaded PDF/image receipts before triggering rules.
- **Cloud deployment:** Production Docker images, managed PostgreSQL/Redis, TLS termination, secret manager integration (e.g., AWS Secrets Manager / GCP Secret Manager), and non-default database credentials.
- **Webhook rate limiting:** Per-IP / per-workflow rate limits and webhook signature verification (HMAC) on `POST /webhooks/{workflow_id}`.
