"""Generate N realistic sample receipts and send them to a BPA workflow webhook.

Each generated receipt includes:
  receipt_id, source, vendor, date, currency, subtotal, tax, total, item_count, items, raw_json

Usage:
    # Preview 5 generated receipts without sending HTTP requests
    python scripts/generate_sample_receipts.py -n 5 --dry-run

    # Generate and send 5 receipts to a workflow webhook
    python scripts/generate_sample_receipts.py -n 5 --workflow-id <WORKFLOW_UUID>
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import random
import secrets
import sys
from typing import Any
import urllib.error
import urllib.request

_VENDORS = [
    ("Kopi Kenangan", "IDR"),
    ("Warung Padang Sederhana", "IDR"),
    ("Indomaret Express", "IDR"),
    ("Sate Khas Senayan", "IDR"),
    ("Gramedia Bookstore", "IDR"),
    ("Bhinneka Tech Store", "IDR"),
    ("Grand Hyatt Catering", "IDR"),
    ("Acme Cloud Hosting", "IDR"),
    ("Nusantara Office Supply", "IDR"),
    ("Bakmi GM", "IDR"),
]

_SMALL_ITEMS = [
    ("Iced Latte", 25000),
    ("Croissant", 18000),
    ("Nasi Goreng", 35000),
    ("Mineral Water", 8000),
    ("Notebook A5", 22000),
    ("Gel Pen Pack", 15000),
    ("Chicken Rice Bowl", 32000),
    ("Green Tea", 14000),
]

_LARGE_ITEMS = [
    ("Office Monitor 27-inch", 320000),
    ("Ergonomic Chair", 450000),
    ("Team Catering Package", 280000),
    ("Printer Toner Cartridge", 190000),
    ("Cloud Server Credit", 500000),
    ("Conference Room Rental", 600000),
    ("Networking Switch", 380000),
    ("Software Seat License", 250000),
]


def make_run_prefix() -> str:
    """Return a unique per-run prefix combining UTC timestamp and random hex."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    return f"SIM-{timestamp}-{secrets.token_hex(3)}"


def generate_receipts(
    count: int,
    *,
    threshold: float = 100000,
    seed: int | None = None,
    currency_override: str | None = None,
    tax_rate: float = 0.10,
    start_id: int = 1,
    run_prefix: str | None = None,
) -> list[dict[str, Any]]:
    """Generate a mix of small (<= threshold) and large (> threshold) receipts with unique IDs."""
    if start_id < 1:
        raise ValueError("start_id must be >= 1.")
    rng = random.Random(seed)
    prefix = (run_prefix.strip() if run_prefix and run_prefix.strip() else make_run_prefix())
    base_date = datetime(2026, 12, 1, tzinfo=timezone.utc)
    receipts: list[dict[str, Any]] = []

    for i in range(1, count + 1):
        # Alternate/mix small and large receipts so even small N (e.g., 5) has both
        is_large = (i % 2 == 0) if count <= 10 else (rng.random() < 0.4)
        vendor, default_currency = rng.choice(_VENDORS)
        currency = currency_override or default_currency
        receipt_date = (base_date + timedelta(days=rng.randint(0, 29))).strftime("%Y-%m-%d")
        receipt_num = start_id + i - 1
        receipt_id = f"{prefix}-{receipt_num:04d}"

        items: list[dict[str, Any]] = []
        if is_large:
            item_lines = rng.randint(1, 3)
            for _ in range(item_lines):
                name, unit_price = rng.choice(_LARGE_ITEMS)
                qty = rng.randint(1, 2)
                line_price = unit_price * qty
                items.append(
                    {
                        "name": name,
                        "qty": qty,
                        "unit_price": unit_price,
                        "price": line_price,
                    }
                )
            subtotal = float(sum(item["price"] for item in items))
            # Guarantee total strictly exceeds threshold
            if subtotal * (1 + tax_rate) <= threshold:
                bump = round(threshold - subtotal + 25000, 2)
                items.append(
                    {
                        "name": "Priority Service Fee",
                        "qty": 1,
                        "unit_price": bump,
                        "price": bump,
                    }
                )
                subtotal += bump
        else:
            item_lines = rng.randint(1, 3)
            budget = threshold / (1 + tax_rate)
            running = 0.0
            for _ in range(item_lines):
                name, unit_price = rng.choice(_SMALL_ITEMS)
                if running + unit_price > budget:
                    continue
                items.append(
                    {
                        "name": name,
                        "qty": 1,
                        "unit_price": unit_price,
                        "price": unit_price,
                    }
                )
                running += unit_price
            if not items:
                items.append(
                    {
                        "name": "Iced Coffee",
                        "qty": 1,
                        "unit_price": 25000,
                        "price": 25000,
                    }
                )
            subtotal = float(sum(item["price"] for item in items))

        tax = round(subtotal * tax_rate, 2)
        total = round(subtotal + tax, 2)

        payload: dict[str, Any] = {
            "receipt_id": receipt_id,
            "source": "generated",
            "vendor": vendor,
            "date": receipt_date,
            "currency": currency,
            "subtotal": subtotal,
            "tax": tax,
            "total": total,
            "item_count": len(items),
            "items": items,
        }
        payload["raw_json"] = json.dumps(payload, ensure_ascii=False)
        receipts.append(payload)

    return receipts


def post_webhook(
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
        description="Generate N realistic sample receipts and send them to a workflow webhook."
    )
    parser.add_argument(
        "-n",
        "--count",
        type=int,
        default=5,
        help="Number of sample receipts to generate (default: 5).",
    )
    parser.add_argument(
        "--workflow-id",
        default=None,
        help="Target workflow UUID (required unless --dry-run is used).",
    )
    parser.add_argument(
        "--api-url",
        default="http://localhost:8000",
        help="FastAPI backend base URL (default: http://localhost:8000).",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=100000,
        help="Threshold separating small and large receipt totals (default: 100000).",
    )
    parser.add_argument(
        "--currency",
        default=None,
        help="Override currency code (default: vendor default, IDR).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Random seed for reproducible item generation (default: 42).",
    )
    parser.add_argument(
        "--start-id",
        type=int,
        default=1,
        help="Starting sequence number for receipt IDs (default: 1).",
    )
    parser.add_argument(
        "--run-prefix",
        default=None,
        help="Optional custom receipt ID prefix (defaults to unique SIM-<timestamp>-<hex>).",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=10,
        help="HTTP request timeout in seconds (default: 10).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print generated receipt JSON without sending webhook requests.",
    )
    args = parser.parse_args()

    if args.count < 1:
        print("Error: --count (-n) must be >= 1.", file=sys.stderr)
        return 2
    if args.start_id < 1:
        print("Error: --start-id must be >= 1.", file=sys.stderr)
        return 2
    if not args.dry_run and not args.workflow_id:
        print("Error: --workflow-id is required unless --dry-run is set.", file=sys.stderr)
        return 2

    receipts = generate_receipts(
        args.count,
        threshold=args.threshold,
        seed=args.seed,
        currency_override=args.currency,
        start_id=args.start_id,
        run_prefix=args.run_prefix,
    )

    large_count = sum(1 for r in receipts if r["total"] > args.threshold)
    small_count = len(receipts) - large_count
    print(
        f"Generated {len(receipts)} sample receipt(s) "
        f"({small_count} <= {args.threshold}, {large_count} > {args.threshold})."
    )

    for idx, receipt in enumerate(receipts, start=1):
        if args.dry_run:
            preview = {k: v for k, v in receipt.items() if k != "raw_json"}
            print(f"\n--- Receipt {idx}: {receipt['receipt_id']} ---")
            print(json.dumps(preview, indent=2, ensure_ascii=False))
            continue

        try:
            status, response = post_webhook(
                api_url=args.api_url,
                workflow_id=args.workflow_id,
                payload=receipt,
                timeout=args.timeout,
            )
            route = "approval" if receipt["total"] > args.threshold else "auto_save"
            print(
                f"[{idx}/{len(receipts)}] {receipt['receipt_id']} "
                f"vendor='{receipt['vendor']}' date={receipt['date']} "
                f"total={receipt['total']} {receipt['currency']} items={receipt['item_count']} "
                f"route={route} -> HTTP {status} run_id={response.get('run_id')}"
            )
        except Exception as exc:
            print(
                f"[{idx}/{len(receipts)}] {receipt['receipt_id']} -> FAILED: {exc}",
                file=sys.stderr,
            )
            return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
