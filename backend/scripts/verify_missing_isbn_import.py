"""Verify the valid-ISBN import (READ-ONLY).

Checks the rows recorded in `docs/.missing-isbn-import-state.json` against the
live catalogue, and re-runs the two-way audit comparison so the drop in
"valid ISBN missing" is proven rather than assumed.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.verify_missing_isbn_import ^
        --csv "<path>"
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from collections import Counter
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from scripts.compare_stock_csv import fetch_books, normalise_isbn  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
STATE = DOCS / ".missing-isbn-import-state.json"
REPORT = DOCS / "missing-isbn-import-verification.json"


def cover_state(url: str) -> str:
    """Classify a stored cover the way the storefront does (128x170 stub / 1x1)."""
    if not url:
        return "none"
    try:
        from PIL import Image

        r = httpx.get(url, timeout=30, follow_redirects=True)
        if r.status_code != 200 or not r.content:
            return f"http_{r.status_code}"
        with Image.open(io.BytesIO(r.content)) as im:
            w, h = im.size
            if w <= 1 or h <= 1:
                return "blank_1x1"
            if "books.google" in url and (w, h) == (128, 170):
                return "google_stub"
            return f"ok_{w}x{h}"
    except Exception as exc:  # noqa: BLE001
        return f"error_{type(exc).__name__}"


def main() -> None:
    from supabase import create_client

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", help="re-run the missing count for this CSV")
    args = parser.parse_args()

    client = create_client(settings.supabase_url, settings.supabase_service_role_key)
    state = json.loads(STATE.read_text(encoding="utf-8"))
    imported = state["inserted"]
    wanted = list(imported.keys())

    rows: list[dict] = []
    for i in range(0, len(wanted), 50):
        rows.extend(
            client.table("books")
            .select("id,slug,title,author,isbn,isbn13,price_cents,stock,format,"
                    "publish_year,subject,sub_subject,category_id,cover_image_url,"
                    "is_active,metadata")
            .in_("isbn13", wanted[i : i + 50])
            .execute()
            .data
        )

    book_ids = [r["id"] for r in rows]
    links: Counter = Counter()
    for i in range(0, len(book_ids), 50):
        for link in (
            client.table("book_categories")
            .select("book_id,category_id")
            .in_("book_id", book_ids[i : i + 50])
            .execute()
            .data
        ):
            links[link["book_id"]] += 1

    stat = {
        "found": len(rows),
        "with_category_id": sum(1 for r in rows if r.get("category_id")),
        "with_book_categories": sum(1 for r in rows if links.get(r["id"], 0) >= 1),
        "with_price": sum(1 for r in rows if (r.get("price_cents") or 0) > 0),
        "with_stock": sum(1 for r in rows if (r.get("stock") or 0) > 0),
        "is_active": sum(1 for r in rows if r.get("is_active") is True),
        "with_metadata": sum(1 for r in rows if r.get("metadata")),
        "covers_stored": sum(1 for r in rows if r.get("cover_image_url")),
        "school_rows": sum(
            1 for r in rows if (r.get("metadata") or {}).get("school_section")
        ),
    }
    print(f"imported in state file : {len(imported)}")
    for key, value in stat.items():
        print(f"{key:22s} : {value}")
    print(f"{'missing from catalogue':22s} : {len(imported) - len(rows)}")

    books = fetch_books()
    seen: Counter = Counter()
    for b in books:
        # `isbn` and `isbn13` normally hold the same value; a book is counted
        # once per distinct normalised ISBN (same rule as the audit).
        for norm in {
            n
            for n in (
                normalise_isbn(b.isbn)[0],
                normalise_isbn(b.isbn13)[0],
            )
            if n
        }:
            seen[norm] += 1
    dup_new = sorted(i for i in wanted if seen.get(i, 0) > 1)
    print(f"{'duplicate new ISBNs':22s} : {len(dup_new)}")

    cover_states = Counter(
        cover_state(r.get("cover_image_url") or "")
        for r in rows
        if r.get("cover_image_url")
    )
    bad_covers = {k: v for k, v in cover_states.items() if not k.startswith("ok_")}
    print(f"{'cover states':22s} : {cover_states.most_common(6)}")

    summary: dict = {
        "state_count": len(imported),
        **stat,
        "missing": len(imported) - len(rows),
        "duplicate_new_isbns": dup_new,
        "cover_states": dict(cover_states),
        "bad_covers": bad_covers,
    }

    if args.csv:
        from scripts.audit_csv_vs_website import compare, load_csv

        csv_books, meta = load_csv(Path(args.csv))
        result = compare(csv_books, fetch_books())
        valid_missing = [
            b for b in result["csv_missing"] if b.isbn_status in ("isbn13", "isbn10")
        ]
        summary["audit"] = {
            "csv_distinct": meta["distinct_books"],
            "web_total": len(fetch_books()),
            "csv_missing_total": len(result["csv_missing"]),
            "csv_missing_valid_isbn": len(valid_missing),
            "csv_missing_valid_isbns": sorted(b.isbn for b in valid_missing),
        }
        print(f"\naudit: missing valid-ISBN books now: {len(valid_missing)}")
        for b in valid_missing:
            print(f"   still missing: {b.isbn} | {b.title[:60]}")

    REPORT.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nreport written: {REPORT}")


if __name__ == "__main__":
    main()
