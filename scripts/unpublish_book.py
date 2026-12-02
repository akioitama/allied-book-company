"""Temporarily hide a book from the storefront, and put it back.

The storefront has no `is_active` flag, and hiding a book must not mean
deleting anything. `books.price_cents` is NOT NULL, so an unpublished book is
moved OUT of every price range the shop can request (negative price) and its
original value is kept in `metadata.unpublished_price_cents`.
To restore, the price is written back from that value and the metadata key is
removed. No other column is touched by either direction.

Usage (from repo root, reads backend/.env):

    python scripts/unpublish_book.py C8206 C8207 --reason "cover under review"
    python scripts/unpublish_book.py C8206 --restore
    python scripts/unpublish_book.py --list            # every hidden book
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / "backend" / ".env"


def load_env() -> None:
    if not ENV.exists():
        return
    for line in ENV.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("codes", nargs="*", help="stock CODEs (metadata.sku)")
    parser.add_argument("--restore", action="store_true", help="make the books visible again")
    parser.add_argument("--list", action="store_true", help="list currently hidden books")
    parser.add_argument("--reason", default="", help="why (stored in metadata)")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    load_env()
    base = os.environ.get("SUPABASE_URL", "").rstrip("/")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
    if not base or not key:
        print("Missing SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY (backend/.env)")
        return 2
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }
    select = "select=id,title,price_cents,metadata,metadata->>sku"

    with httpx.Client(timeout=30.0) as client:
        if args.list:
            res = client.get(
                f"{base}/rest/v1/books",
                params={"select": "id,title,price_cents,metadata", "metadata->>unpublished": "eq.true"},
                headers=headers,
            )
            res.raise_for_status()
            for row in res.json():
                meta = row.get("metadata") or {}
                print(
                    f"{meta.get('sku', '?'):10s} {row['title'][:70]:70s} "
                    f"price={row['price_cents']} restore={meta.get('unpublished_price_cents')}"
                )
            return 0

        if not args.codes:
            parser.error("give at least one CODE (or --list)")

        failed = 0
        for code in args.codes:
            code = code.strip().upper()
            res = client.get(
                f"{base}/rest/v1/books",
                params={"select": "id,title,price_cents,metadata", "metadata->>sku": f"eq.{code}", "limit": "1"},
                headers=headers,
            )
            res.raise_for_status()
            rows = res.json()
            if not rows:
                print(f"{code}: no book with this CODE")
                failed += 1
                continue
            row = rows[0]
            meta = dict(row.get("metadata") or {})
            if args.restore:
                original = meta.get("unpublished_price_cents")
                if original is None:
                    print(f"{code}: not hidden, nothing to restore")
                    continue
                meta.pop("unpublished_price_cents", None)
                meta.pop("unpublished", None)
                meta.pop("unpublished_reason", None)
                payload = {"price_cents": int(original), "metadata": meta}
            else:
                if meta.get("unpublished"):
                    print(f"{code}: already hidden")
                    continue
                meta["unpublished_price_cents"] = row["price_cents"]
                meta["unpublished"] = True
                if args.reason:
                    meta["unpublished_reason"] = args.reason[:200]
                payload = {"price_cents": -1, "metadata": meta}
            action = "RESTORE" if args.restore else "HIDE"
            if args.dry_run:
                print(f"[dry-run] {code}: {action} {row['title'][:60]} -> {json.dumps(payload)[:160]}")
                continue
            patch = client.patch(
                f"{base}/rest/v1/books", params={"id": f"eq.{row['id']}"}, headers=headers, json=payload
            )
            if patch.status_code >= 400:
                print(f"{code}: FAILED {patch.status_code} {patch.text[:160]}")
                failed += 1
                continue
            print(f"{code}: {action} {row['title'][:60]}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
