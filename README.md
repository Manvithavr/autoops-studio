# AutoOps Studio (BPA Platform)

**AutoOps Studio** is a business process automation (BPA) platform built with **FastAPI**, **Celery**, **Redis**, **PostgreSQL**, and **React (Vite)**. It ingests webhook or IMAP email events, evaluates JSON condition trees safely (no `eval()`), executes pluggable connector actions with exponential-backoff retries and dead-lettering, pauses cleanly for expiring single-use human approvals, and records every event in an append-only SHA-256 hash-chained audit log.

## Project Overview

- **Workflow Engine:** Versioned JSON workflow definitions (`name`, `version`) stored in PostgreSQL, triggered via webhook (`POST /webhooks/{workflow_id}`) or IMAP email polling, and executed asynchronously by Celery workers.
- **Safe JSON Rule Engine:** Evaluates nested `all` / `any` / `not` trees and comparisons (`eq`, `ne`, `gt`, `gte`, `lt`, `lte`, `in`, `not_in`, `contains`, `starts_with`, `ends_with`, `exists`) with zero `eval()` / `exec()` usage. Every rule decision is audited.
- **Connector Framework:** Common `BaseConnector` interface with:
  - **Database (`database`)** — Parameterized SQL via SQLAlchemy with idempotent `ON CONFLICT (receipt_id) DO NOTHING` support.
  - **SMTP Email (`smtp`)** — Plain/HTML emails with `STARTTLS` / `SMTP_SSL` support.
  - **Google Sheets (`google_sheets`)** — Read, append, and update spreadsheet rows via a service account.
- **Human Approval Steps:** Non-blocking `approval` steps pause the run (`waiting_approval`), release the Celery worker immediately, and email an expiring single-use link (`/approvals/<token>`). Decisions can be submitted from the emailed link or from the **Pending Approvals** UI with a manager/admin key.
- **Retries & Dead Letters:** Exponential backoff for transient network/SMTP/DB/HTTP errors without repeating steps that already completed. Permanent errors and exhausted retries are moved to `dead_letters`.
- **Tamper-Evident Audit Log:** Append-only SHA-256 hash chain (`prev_hash` → `entry_hash`) protected by PostgreSQL `BEFORE UPDATE OR DELETE` and `BEFORE TRUNCATE` triggers, verifiable end to end via `GET /audit-log/verify`.
- **Minimal API-Key RBAC:** Two roles (`admin` and `manager`) configured via `.env` (`ADMIN_API_KEY` and `MANAGER_API_KEY`). The React sidebar keeps the key strictly in memory.
- **Admin UI (React + Vite):** Clean sidebar layout featuring Dashboard, Workflows (recipe templates + JSON editor + **Run workflow** modal), Runs (step-by-step timeline + auto-refresh), Pending Approvals (direct Approve/Reject), Dead Letters, and Audit Log (one-click **Verify Hash Chain**).

## Architecture Diagram

```mermaid
flowchart LR
    UI["React Admin UI<br/>(AutoOps Studio :5173)"] -->|X-API-Key| API["FastAPI Backend (:8000)"]
    WH["Webhook / Scripts<br/>(generate_sample_receipts.py / CORD)"] -->|POST /webhooks/:id| API
    IMAP["IMAP Inbox"] -->|Celery Beat poll| BEAT["Celery Beat"]
    BEAT --> REDIS[("Redis :6379<br/>Broker & Result Backend")]
    API --> PG[("PostgreSQL :5432<br/>workflows, runs, step_runs,<br/>approvals, dead_letters,<br/>audit_log, processed_emails, receipts")]
    API -->|enqueue task| REDIS
    REDIS --> WORKER["Celery Worker"]
    WORKER --> RULES["Safe Rule Engine<br/>(all / any / not)"]
    RULES --> CONN["Connectors<br/>(Database, SMTP, Google Sheets)"]
    WORKER --> PG
    CONN -->|approval link email| SMTP["SMTP / Mailpit (:1025 / :8025)"]
    SMTP -->|one-time /approvals/:token| UI
    UI -->|GET /audit-log/verify| API
```

## Project Structure

```text
bpa-platform/
├── .env.example
├── .gitignore
├── docker-compose.yml
├── README.md
├── benchmarks/
│   ├── latest_results.json          # Saved 60-receipt benchmark output
│   └── run_100.json                 # Saved 100-receipt benchmark output
├── workflows/
│   ├── cord_receipt_workflow.json   # CORD receipt routing definition
│   ├── retry_demo_always_fail.json  # Simulated outage -> dead-letter demo
│   ├── retry_demo_recover.json      # Simulated fail-twice-then-succeed demo
│   └── sample_receipt_workflow.json # Synthetic receipt routing definition
├── scripts/
│   ├── benchmark_receipts.py        # Measures success rate, latency & runs/min
│   ├── generate_sample_receipts.py  # Generates N unique synthetic receipts
│   └── send_cord_receipts.py        # Reads CORD v1/v2/Parquet receipts
├── backend/
│   ├── Dockerfile
│   ├── pytest.ini
│   ├── requirements.txt
│   ├── alembic.ini
│   ├── alembic/versions/            # 0001 → 0007 migrations
│   ├── app/
│   │   ├── main.py
│   │   ├── auth.py                  # Constant-time X-API-Key RBAC
│   │   ├── config.py
│   │   ├── db.py
│   │   ├── celery_app.py
│   │   ├── models/entities.py
│   │   ├── schemas/entities.py
│   │   ├── routers/                 # auth, workflows, webhooks, triggers, runs, approvals, dead_letters, audit
│   │   ├── services/                # audit, rules, approvals, retries, imap_trigger
│   │   ├── connectors/              # base, registry, database, smtp, google_sheets, simulated
│   │   └── tasks/                   # workflow_tasks, imap_tasks
│   └── tests/                       # 103 pytest unit + end-to-end tests
└── frontend/
    ├── Dockerfile
    ├── package.json
    ├── vite.config.js
    └── src/
        ├── App.jsx
        ├── ApprovalPage.jsx         # Standalone one-time emailed approval page
        ├── api.js                   # In-memory X-API-Key client
        ├── recipes.js               # Workflow recipe templates & payload builder
        ├── styles.css
        ├── components/              # CopyButton, StatusBadge
        └── pages/                   # Dashboard, Workflows, Runs, Approvals, DeadLetters, AuditLog
```

## Setup Instructions

1. **Copy `.env.example` to `.env`** and set `ADMIN_API_KEY` and `MANAGER_API_KEY` (never commit `.env`):
   ```powershell
   Copy-Item .env.example .env
   ```

2. **Start all 6 services** (`postgres`, `redis`, `backend`, `celery_worker`, `celery_beat`, `frontend`):
   ```powershell
   docker compose up --build -d
   ```

3. **Run Alembic database migrations** (applies `0001` through `0007`):
   ```powershell
   docker compose exec backend alembic upgrade head
   ```

4. **Optional local SMTP inbox (Mailpit) for approval emails:**
   ```powershell
   docker run -d --name mailpit --network bpa-platform_default -p 8025:8025 -p 1025:1025 axllent/mailpit
   ```
   Set `SMTP_HOST=mailpit`, `SMTP_PORT=1025`, `SMTP_FROM_EMAIL=noreply@example.com`, `SMTP_USE_TLS=false`, `SMTP_USE_SSL=false` in `.env`, then restart `celery_worker`:
   ```powershell
   docker compose up -d celery_worker
   ```

5. **Open AutoOps Studio:**
   - Admin UI: `http://localhost:5173` (enter `ADMIN_API_KEY` or `MANAGER_API_KEY` in the sidebar **Access key** box and click **Unlock**)
   - FastAPI Swagger docs: `http://localhost:8000/docs`
   - Mailpit inbox (if started): `http://localhost:8025`

## `.env.example` Configuration Reference

All secrets and environment-specific settings live in `.env` (gitignored); [.env.example](.env.example) documents placeholders only:

| Variable(s) | Purpose |
|---|---|
| `ADMIN_API_KEY` | Secret key for the **`admin`** role. Required (`401`/`403` otherwise) to create workflows (`POST /workflows`); also grants full read and approval access. |
| `MANAGER_API_KEY` | Secret key for the **`manager`** role. Allows reading workflows, runs, approvals, dead letters, and audit logs, plus approving/rejecting from the Pending Approvals UI (`POST /approvals/id/{id}/decision`). Denied on `POST /workflows` (`403`). |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_PORT` | Local PostgreSQL container credentials and exposed port (`5432`). Replace defaults outside local dev. |
| `REDIS_PORT`, `REDIS_URL` | Redis broker/result backend port (`6379`) and connection URL for FastAPI/Celery. |
| `DATABASE_URL` | SQLAlchemy connection string used by FastAPI, Celery, and Alembic. |
| `CONNECTOR_DATABASE_URL` | Optional separate target DB for `database` workflow actions (defaults to `DATABASE_URL` when empty). |
| `CORS_ORIGINS`, `BACKEND_PORT`, `FRONTEND_PORT`, `VITE_API_URL` | CORS allow-list, service ports (`8000` / `5173`), and frontend API base URL. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_USE_TLS`, `SMTP_USE_SSL`, `SMTP_TIMEOUT` | SMTP credentials used by `smtp` actions and `approval` step emails. |
| `FRONTEND_URL`, `APPROVAL_TOKEN_TTL_MINUTES` | Base URL embedded in emailed approval links and default token expiry in minutes (`60`). |
| `ACTION_MAX_RETRIES`, `ACTION_RETRY_BASE_DELAY_SECONDS`, `ACTION_RETRY_MAX_DELAY_SECONDS` | Exponential backoff retry limits (`3`, `2s`, `60s`) for temporary connector errors. |
| `IMAP_HOST`, `IMAP_PORT`, `IMAP_USERNAME`, `IMAP_PASSWORD`, `IMAP_MAILBOX`, `IMAP_USE_SSL`, `IMAP_SEARCH_CRITERIA`, `IMAP_MARK_SEEN`, `IMAP_TIMEOUT`, `IMAP_POLL_INTERVAL_SECONDS` | Optional IMAP email trigger polling settings used by Celery Beat and `POST /triggers/imap/poll`. |
| `GOOGLE_SERVICE_ACCOUNT_FILE`, `GOOGLE_SERVICE_ACCOUNT_JSON` | Optional Google Sheets credentials (place downloaded key JSON files inside gitignored `secrets/`). |

## API Summary

| Method & Path | Auth | Description |
|---|---|---|
| `GET /health` | Public | PostgreSQL + Redis health check. |
| `GET /auth/me` | `manager` or `admin` | Returns the active role for the provided `X-API-Key`. |
| `POST /workflows` | **`admin` only** | Create a versioned workflow definition (`201 Created`, `409` on duplicate `(name, version)`). |
| `GET /workflows` | `manager` or `admin` | List workflows (`is_active`, `limit`, `offset`). |
| `POST /webhooks/{workflow_id}` | Webhook | Create a `pending` run and enqueue it in Celery (`202 Accepted`). |
| `POST /triggers/imap/poll` | Public | Manually poll the configured IMAP mailbox once (deduplicated via `processed_emails`). |
| `GET /runs`, `GET /runs/{run_id}` | `manager` or `admin` | List runs (filter by `status`, `workflow_id`) and inspect ordered `step_runs`. |
| `GET /approvals` | `manager` or `admin` | List approvals (`status`, `run_id` filters; never exposes `token_hash`). |
| `POST /approvals/id/{approval_id}/decision` | `manager` or `admin` | Approve or reject from the Pending Approvals UI (optional comment). |
| `GET /approvals/{token}`, `POST /approvals/{token}/decision` | Single-use token | Load and submit emailed approval links without requiring an API key (`409` reused, `410` expired). |
| `GET /dead-letters` | `manager` or `admin` | List failed/exhausted jobs (`run_id`, `resolved` filters). |
| `POST /dead-letters/{id}/resolve` | `manager` or `admin` | Mark a dead letter as resolved with an optional note (recorded in `audit_log`). |
| `GET /audit-log` | `manager` or `admin` | List SHA-256 hash-chained audit entries (`entity_type`, `entity_id` filters). |
| `GET /audit-log/verify` | `manager` or `admin` | Verify every entry from sequence `1` to the latest; reports exact `broken_at_sequence` and `broken_at_id` if tampered. |

## Data Used

The platform is tested with **synthetic receipts modeled on the CORD receipt format** (generated by [scripts/generate_sample_receipts.py](scripts/generate_sample_receipts.py)):
- Each receipt carries `receipt_id` (unique per run via `SIM-<UTC_TIMESTAMP>-<HEX>-<SEQ>`), `source`, `vendor`, `date`, `currency` (`IDR`), `subtotal`, `tax` (10%), `total`, `item_count`, `items`, and `raw_json`.
- Totals alternate between small (`<= 100000`, routed to `save_receipt_to_db` with `ON CONFLICT (receipt_id) DO NOTHING`) and large (`> 100000`, routed to `manager_approval`).
- If you download the real CORD v1/v2/Parquet dataset locally into `data/` (gitignored), [scripts/send_cord_receipts.py](scripts/send_cord_receipts.py) parses `valid_line` / `gt_parse` / `ground_truth` into the same payload format.

## Test Results

### Automated Pytest Suite

```powershell
docker compose exec backend pytest -v
```

Latest result: **`103 passed in 4.15s`** covering:
- `test_e2e_workflow.py` — Full pipeline: webhook → rules → approval (approve & reject, single-use token `409`) → actions (SMTP + idempotent SQLite DB) → exponential backoff retries without repeating completed steps → dead-lettering on exhausted retries → hash-chain verification & tamper detection.
- `test_auth.py` — `ADMIN_API_KEY` / `MANAGER_API_KEY` enforcement (`401`, `403`, `503`), route guards, and keyless emailed approval tokens.
- `test_approvals.py` — Token hashing, expiry (`410`), single-use enforcement (`409`), and non-leakage in audit logs.
- `test_audit_log.py` — Valid/empty chains, tampered fields/links, deleted entries, and PostgreSQL trigger checks.
- `test_dead_letters.py` — Resolving dead letters with/without notes, `409` duplicate resolve, `404` missing entry, and role guard.
- `test_receipt_idempotency.py` — Duplicate insert returns `rowcount=1` then `0` with 1 row remaining, plus migration `0007`.
- `test_simulated_connector.py` — `simulated_api` fail-twice-then-succeed, always-fail temporary errors, and validation.
- `test_rules.py`, `test_connectors.py`, `test_imap_and_sheets.py`, `test_retries.py` — Rule operators (no `eval()`), connectors, IMAP deduplication, and backoff classification.

### Live Benchmarks

Saved in [benchmarks/latest_results.json](benchmarks/latest_results.json) (60 receipts) and [benchmarks/run_100.json](benchmarks/run_100.json) (100 receipts), run against `sample-receipt-routing` with Mailpit SMTP enabled:

| Metric | 60 Receipts (`latest_results.json`) | 100 Receipts (`run_100.json`) |
|---|---|---|
| Status split | `29` `completed`, `31` `waiting_approval` | `54` `completed`, `46` `waiting_approval` |
| Enqueue errors / timeouts | `0` / `0` | `0` / `0` |
| **Success rate** | **`100.0%`** | **`100.0%`** |
| Total batch elapsed | `2.67 s` | `3.69 s` |
| **Average time per run** | **`1.05 s`** (p95 `2.06 s`, max `2.15 s`) | **`1.66 s`** (p95 `3.01 s`, max `3.16 s`) |
| **Throughput** | **`1,346.95 runs/min`** | **`1,626.14 runs/min`** |
| Audit hash chain verified | **`true` (`1,770 / 1,770`)** | **`true` (`2,678 / 2,678`)** |

## Retries & Dead-Letter Demo

Use the built-in `simulated_api` connector (driven by PostgreSQL `step_run.attempt`) with [workflows/retry_demo_recover.json](workflows/retry_demo_recover.json) and [workflows/retry_demo_always_fail.json](workflows/retry_demo_always_fail.json):

```powershell
# Fails attempts 1 & 2 with temporary timeout, succeeds on attempt 3 (0 dead letters)
Invoke-RestMethod -Method Post -Uri "http://localhost:8000/webhooks/<RETRY_RECOVER_WORKFLOW_ID>" -ContentType "application/json" -Body '{"demo":"fail_2_then_succeed"}'

# Always fails until max_retries=2 exhausts -> moves to Dead Letters with retry_count=2
Invoke-RestMethod -Method Post -Uri "http://localhost:8000/webhooks/<RETRY_ALWAYS_FAIL_WORKFLOW_ID>" -ContentType "application/json" -Body '{"demo":"always_fail"}'
```

## Running Scripts & Benchmarks

```powershell
# 1. Run backend tests (unit + end-to-end)
docker compose exec backend pytest -v

# 2. Check frontend production build
docker compose exec frontend npm run build

# 3. Preview or send N unique synthetic receipts
python scripts/generate_sample_receipts.py -n 5 --dry-run
python scripts/generate_sample_receipts.py -n 5 --workflow-id <WORKFLOW_UUID>

# 4. Run the 50-100 receipt benchmark and save JSON results
python scripts/benchmark_receipts.py -n 60 --workflow-id <WORKFLOW_UUID> --output benchmarks/latest_results.json

# 5. Send real CORD receipts (if placed in data/)
python scripts/send_cord_receipts.py --data-dir data -n 5 --dry-run
python scripts/send_cord_receipts.py --data-dir data --workflow-id <WORKFLOW_UUID> -n 5
```

## Security and Next Steps

### Already in Place

- **Minimal API-key RBAC:** Constant-time (`secrets.compare_digest`) `X-API-Key` validation for `admin` (can create workflows) and `manager` (can approve/reject and read operational pages). Keys live in `.env` and are stored strictly in memory in the React UI.
- **Expiring, single-use approval links:** Tokens are generated with `secrets.token_urlsafe(32)` and stored **only** as SHA-256 hashes (`approvals.token_hash`). Decisions lock the row with `SELECT ... FOR UPDATE`, enforce `used_at` and `expires_at` (`409 Conflict` on reuse, `410 Gone` on expiry), never write tokens or hashes to `audit_log`, and show clear used/expired messages in the UI.
- **Secrets kept in `.env`:** All DB, SMTP, IMAP, Google Sheets, and API-key values are loaded from `.env` via `pydantic-settings`. `.gitignore` excludes `.env`, `.env.*` (keeping `.env.example`), `data/`, `secrets/`, `*credentials*.json`, `*service-account*.json`, `*service_account*.json`, `__pycache__/`, `*.pyc`, `node_modules/`, `build/`, `dist/`, virtualenvs, `.pytest_cache/`, and `celerybeat-schedule*`.
- **Append-only hash-chained audit log:** SHA-256 chain serialized with PostgreSQL advisory lock, protected against `UPDATE`, `DELETE`, and `TRUNCATE` by database triggers (`0005_audit_log_immutability`), and verifiable end to end via `GET /audit-log/verify`.
- **Idempotent database inserts:** `receipts` enforces `UNIQUE (receipt_id)` (`0007_receipts_unique_receipt_id`) and receipt workflows use `INSERT ... ON CONFLICT (receipt_id) DO NOTHING`.

### Planned Improvements

- **Full user authentication & RBAC:** Replace shared API keys with user accounts/SSO (JWT/OAuth2) and per-user audit attribution (only managers can approve, only admins can edit workflows).
- **Slack approvals:** Send interactive Approve/Reject buttons directly to Slack channels in addition to email links.
- **Drag-and-drop workflow builder:** Visual node editor generating the existing JSON workflow definition schema.
- **OCR for receipt images:** Extract structured fields directly from uploaded PDF/image receipts before rule evaluation.
- **Cloud deployment:** Production Docker images, managed PostgreSQL/Redis, TLS termination, secret manager integration, and rotated non-default database credentials.
- **Webhook rate limiting & signing:** Per-IP / per-workflow rate limits and HMAC signature verification on `POST /webhooks/{workflow_id}`.
