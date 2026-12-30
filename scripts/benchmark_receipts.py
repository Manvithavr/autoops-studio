"""Benchmark AutoOps Studio by sending 50-100 unique generated receipts and saving results.

Measures:
  - Success rate (% of runs reaching `completed` or `waiting_approval`)
  - Average, min, max, and p95 end-to-end time per run (seconds)
  - Throughput (runs per minute)
  - Audit log hash-chain verification status after the batch

Usage:
    python scripts/benchmark_receipts.py -n 60 --workflow-id <WORKFLOW_UUID>
    python scripts/benchmark_receipts.py -n 100 --workflow-id <WORKFLOW_UUID> --output benchmarks/run_100.json
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import sys
import time
from typing import Any
import urllib.error
import urllib.request

# Reuse the receipt generator from the same scripts/ folder
sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate_sample_receipts import generate_receipts  # noqa: E402

_TERMINAL_STATES = frozenset({"completed", "waiting_approval", "failed", "cancelled"})
_SUCCESS_STATES = frozenset({"completed", "waiting_approval"})


def _load_api_key(explicit_key: str | None) -> str:
    if explicit_key:
        return explicit_key.strip()
    for env_name in ("MANAGER_API_KEY", "ADMIN_API_KEY"):
        value = os.environ.get(env_name, "").strip()
        if value:
            return value
    env_file = Path(__file__).resolve().parent.parent / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            for env_name in ("MANAGER_API_KEY=", "ADMIN_API_KEY="):
                if line.startswith(env_name):
                    val = line.split("=", 1)[1].strip()
                    if val:
                        return val
    return ""


def _http_json(
    method: str,
    url: str,
    *,
    payload: dict[str, Any] | None = None,
    api_key: str = "",
    timeout: int = 15,
) -> tuple[int, Any]:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["X-API-Key"] = api_key
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {url} -> HTTP {exc.code}: {detail}") from exc


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    rank = max(0, min(len(sorted_values) - 1, math.ceil((pct / 100.0) * len(sorted_values)) - 1))
    return sorted_values[rank]


def run_benchmark(
    *,
    count: int,
    workflow_id: str,
    api_url: str,
    api_key: str,
    threshold: float,
    poll_timeout_seconds: float,
    poll_interval_seconds: float,
    seed: int,
) -> dict[str, Any]:
    base_url = api_url.rstrip("/")
    receipts = generate_receipts(count, threshold=threshold, seed=seed)

    batch_start = time.perf_counter()
    submitted: list[dict[str, Any]] = []
    enqueue_errors: list[dict[str, Any]] = []

    for receipt in receipts:
        t0 = time.perf_counter()
        try:
            _, resp = _http_json(
                "POST",
                f"{base_url}/webhooks/{workflow_id}",
                payload=receipt,
                api_key=api_key,
            )
            submitted.append(
                {
                    "receipt_id": receipt["receipt_id"],
                    "run_id": resp["run_id"],
                    "total": receipt["total"],
                    "submitted_at": t0,
                    "status": "pending",
                    "finished_at": None,
                }
            )
        except Exception as exc:
            enqueue_errors.append({"receipt_id": receipt["receipt_id"], "error": str(exc)})

    pending_by_id = {item["run_id"]: item for item in submitted}
    deadline = time.perf_counter() + poll_timeout_seconds

    while pending_by_id and time.perf_counter() < deadline:
        done_ids: list[str] = []
        # Fetch recent runs in one bulk request per poll cycle
        _, recent_runs = _http_json(
            "GET",
            f"{base_url}/runs?workflow_id={workflow_id}&limit=200",
            api_key=api_key,
        )
        now = time.perf_counter()
        run_map = {r["id"]: r for r in recent_runs}
        for run_id, item in pending_by_id.items():
            run_data = run_map.get(run_id)
            if run_data and run_data.get("status") in _TERMINAL_STATES:
                item["status"] = run_data["status"]
                item["finished_at"] = now
                done_ids.append(run_id)
        for run_id in done_ids:
            pending_by_id.pop(run_id, None)
        if pending_by_id:
            time.sleep(poll_interval_seconds)

    batch_elapsed = time.perf_counter() - batch_start

    durations: list[float] = []
    status_counts: Counter[str] = Counter()
    for item in submitted:
        status_counts[item["status"]] += 1
        if item["finished_at"] is not None:
            durations.append(item["finished_at"] - item["submitted_at"])

    durations.sort()
    succeeded = sum(count for status, count in status_counts.items() if status in _SUCCESS_STATES)
    success_rate = round((succeeded / count) * 100.0, 2) if count else 0.0
    avg_time = round(sum(durations) / len(durations), 4) if durations else 0.0
    runs_per_min = round((len(durations) / batch_elapsed) * 60.0, 2) if batch_elapsed > 0 else 0.0

    _, audit_verify = _http_json("GET", f"{base_url}/audit-log/verify", api_key=api_key)

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "workflow_id": workflow_id,
        "total_receipts": count,
        "enqueued": len(submitted),
        "enqueue_errors": len(enqueue_errors),
        "finished": len(durations),
        "timed_out": len(pending_by_id),
        "succeeded": succeeded,
        "success_rate_percent": success_rate,
        "status_counts": dict(status_counts),
        "batch_elapsed_seconds": round(batch_elapsed, 4),
        "avg_time_per_run_seconds": avg_time,
        "min_time_per_run_seconds": round(durations[0], 4) if durations else 0.0,
        "p95_time_per_run_seconds": round(_percentile(durations, 95), 4) if durations else 0.0,
        "max_time_per_run_seconds": round(durations[-1], 4) if durations else 0.0,
        "runs_per_minute": runs_per_min,
        "audit_chain_valid": bool(audit_verify.get("valid")),
        "audit_checked_entries": audit_verify.get("checked_entries"),
        "audit_total_entries": audit_verify.get("total_entries"),
        "sample_errors": enqueue_errors[:5],
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark AutoOps Studio on 50-100 unique generated receipts."
    )
    parser.add_argument("-n", "--count", type=int, default=60, help="Number of receipts (default: 60).")
    parser.add_argument("--workflow-id", required=True, help="Target workflow UUID.")
    parser.add_argument("--api-url", default="http://localhost:8000", help="Backend base URL.")
    parser.add_argument("--api-key", default=None, help="API key (defaults to MANAGER_API_KEY / .env).")
    parser.add_argument("--threshold", type=float, default=100000, help="Small/large threshold (default: 100000).")
    parser.add_argument("--timeout", type=float, default=180.0, help="Max wait seconds for all runs.")
    parser.add_argument("--poll-interval", type=float, default=0.5, help="Poll interval in seconds.")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for receipt generation.")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("benchmarks/latest_results.json"),
        help="Output JSON results path (default: benchmarks/latest_results.json).",
    )
    args = parser.parse_args()

    if args.count < 1:
        print("Error: --count must be >= 1.", file=sys.stderr)
        return 2

    api_key = _load_api_key(args.api_key)
    if not api_key:
        print(
            "Error: No API key found. Pass --api-key or set MANAGER_API_KEY / ADMIN_API_KEY in .env.",
            file=sys.stderr,
        )
        return 2

    results = run_benchmark(
        count=args.count,
        workflow_id=args.workflow_id,
        api_url=args.api_url,
        api_key=api_key,
        threshold=args.threshold,
        poll_timeout_seconds=args.timeout,
        poll_interval_seconds=args.poll_interval,
        seed=args.seed,
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    print(f"Benchmark saved to {args.output}")
    print(json.dumps(results, indent=2))
    return 0 if results["audit_chain_valid"] and results["timed_out"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
