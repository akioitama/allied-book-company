"""Backfill category_id / book_categories for already-imported stock books.

Only touches rows this import created (metadata.source = stock-csv-import) that
have no category yet. Never modifies any other book.

    .venv\\Scripts\\python.exe -m scripts.backfill_import_categories
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from scripts.plan_stock_import import analyse, load_categories  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    from supabase import create_client

    from scripts.compare_stock_csv import fetch_books

    client = create_client(settings.supabase_url, settings.supabase_service_role_key)
    cats = load_categories(client)

    csv_path = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if csv_path is None:
        raise SystemExit("usage: backfill_import_categories <csv> [resolved]")
    resolved_path = Path(
        sys.argv[2] if len(sys.argv) > 2
        else ROOT / ".tmp-subject-resolve" / "subjects_staging.csv"
    )

    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        raw = list(csv.DictReader(handle))
    with resolved_path.open(encoding="utf-8-sig", newline="") as handle:
        resolved = {
            (r.get("code") or "").strip(): (r.get("slug") or "").strip()
            for r in csv.DictReader(handle)
        }

    books = fetch_books()
    result = analyse(raw, books, cats, resolved)

    # These books are already inserted, so `analyse` no longer lists them as
    # missing. Resolve their shelves straight from the resolver output instead.
    slug_by_isbn: dict[str, str] = {}
    for r in csv.DictReader(resolved_path.open(encoding="utf-8-sig", newline="")):
        isbn = (r.get("isbn") or "").strip()
        slug = (r.get("slug") or "").strip()
        if isbn and slug:
            slug_by_isbn[isbn] = slug
    # Fall back to CSV ISBN -> CODE -> slug for rows the resolver keyed by code.
    code_to_slug = resolved
    for r in raw:
        isbn = (r.get("ISBN") or "").strip()
        code = (r.get("CODE") or "").strip()
        if isbn and code and code_to_slug.get(code) and isbn not in slug_by_isbn:
            slug_by_isbn[isbn] = code_to_slug[code]

    imported = (
        client.table("books")
        .select("id,isbn,category_id,metadata")
        .eq("metadata->>source", "stock-csv-import")
        .execute()
        .data
    )
    fixed = 0
    for row in imported:
        if row.get("category_id"):
            continue
        slug = slug_by_isbn.get(row.get("isbn") or "")
        if not slug:
            continue
        cat = cats.get(slug)
        if not cat:
            continue
        client.table("books").update({"category_id": cat["id"]}).eq(
            "id", row["id"]
        ).execute()
        try:
            client.table("book_categories").insert(
                {"book_id": row["id"], "category_id": cat["id"]}
            ).execute()
        except Exception:  # noqa: BLE001 - duplicate link is harmless
            pass
        fixed += 1
        print(f"  linked {row['isbn']} -> {slug}")
    print(f"backfilled: {fixed}")


if __name__ == "__main__":
    main()
