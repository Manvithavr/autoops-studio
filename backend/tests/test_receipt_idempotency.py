import json
from pathlib import Path

from sqlalchemy import create_engine, text

from app.connectors.database import DatabaseConnector

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def test_sending_same_receipt_twice_results_in_one_row():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE receipts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    receipt_id TEXT NOT NULL UNIQUE,
                    source TEXT,
                    total NUMERIC,
                    subtotal NUMERIC,
                    tax NUMERIC,
                    item_count INTEGER NOT NULL DEFAULT 0,
                    raw_fields TEXT NOT NULL DEFAULT '{}'
                )
                """
            )
        )

    connector = DatabaseConnector(engine=engine)
    config = {
        "query": (
            "INSERT INTO receipts "
            "(receipt_id, source, total, subtotal, tax, item_count, raw_fields) "
            "VALUES (:receipt_id, :source, :total, :subtotal, :tax, :item_count, :raw_fields) "
            "ON CONFLICT (receipt_id) DO NOTHING"
        ),
        "params": {
            "receipt_id": "{{receipt_id}}",
            "source": "{{source}}",
            "total": "{{total}}",
            "subtotal": "{{subtotal}}",
            "tax": "{{tax}}",
            "item_count": "{{item_count}}",
            "raw_fields": "{{raw_json}}",
        },
    }
    payload = {
        "receipt_id": "REC-DUP-001",
        "source": "generated",
        "total": 41800,
        "subtotal": 38000,
        "tax": 3800,
        "item_count": 2,
        "raw_json": json.dumps({"vendor": "Kopi Kenangan", "total": 41800}),
    }

    first = connector.execute(config, payload)
    second = connector.execute(config, payload)

    assert first["rowcount"] == 1
    assert second["rowcount"] == 0

    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT receipt_id, total, item_count FROM receipts WHERE receipt_id = :rid"),
            {"rid": "REC-DUP-001"},
        ).all()

    assert len(rows) == 1
    assert rows[0][0] == "REC-DUP-001"
    assert float(rows[0][1]) == 41800.0
    assert rows[0][2] == 2


def test_receipt_workflows_use_on_conflict_do_nothing():
    for filename in ("sample_receipt_workflow.json", "cord_receipt_workflow.json"):
        wf_path = _REPO_ROOT / "workflows" / filename
        if not wf_path.exists():
            continue
        data = json.loads(wf_path.read_text(encoding="utf-8"))
        db_steps = [
            step for step in data["definition"]["steps"] if step.get("type") == "database"
        ]
        assert db_steps, f"No database step found in {filename}"
        for step in db_steps:
            query = step["config"]["query"]
            assert "ON CONFLICT (receipt_id) DO NOTHING" in query


def test_migration_0007_deduplicates_and_adds_unique_constraint():
    migration_path = (
        Path(__file__).resolve().parent.parent
        / "alembic"
        / "versions"
        / "0007_receipts_unique_receipt_id.py"
    )
    source = migration_path.read_text(encoding="utf-8")
    assert "PARTITION BY receipt_id" in source
    assert "ROW_NUMBER()" in source
    assert "uq_receipts_receipt_id" in source
    assert "create_unique_constraint" in source
    assert "drop_constraint" in source
