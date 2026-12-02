"""Write the stock-import report CSVs (READ-ONLY against production)."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from scripts.plan_stock_import import analyse, load_categories  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
STATE = DOCS / ".stock-import-state.json"


def main() -> None:
    from supabase import create_client

    from scripts.compare_stock_csv import fetch_books

    csv_path = Path(sys.argv[1])
    resolved_path = Path(sys.argv[2])

    client = create_client(settings.supabase_url, settings.supabase_service_role_key)
    cats = load_categories(client)
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        raw = list(csv.DictReader(handle))
    with resolved_path.open(encoding="utf-8-sig", newline="") as handle:
        resolved_rows = list(csv.DictReader(handle))
    resolved = {(r.get("code") or "").strip(): (r.get("slug") or "").strip()
                for r in resolved_rows}
    tax = {(r.get("code") or "").strip(): ((r.get("subject") or "").strip(),
                                           (r.get("sub_subject") or "").strip())
           for r in resolved_rows}

    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {
        "inserted": {}, "failed": {}, "skipped": {}}

    rows_by_code = {(r.get("CODE") or "").strip(): r for r in raw}

    # --- imported list --------------------------------------------------
    imported = (
        client.table("books")
        .select("id,isbn,slug,title,author,price_cents,stock,category_id,"
                "subject,sub_subject,cover_image_url,created_at")
        .eq("metadata->>source", "stock-csv-import")
        .order("created_at")
        .execute()
        .data
    )
    p = DOCS / "stock-books-imported.csv"
    with p.open("w", encoding="utf-8", newline="") as handle:
        w = csv.writer(handle)
        w.writerow(["book_id", "isbn", "slug", "title", "author", "price_cents",
                    "stock", "subject", "sub_subject", "category_linked",
                    "cover_image_url", "cover_status"])
        for b in imported:
            w.writerow([
                b["id"], b.get("isbn") or "", b["slug"], b["title"], b["author"],
                b["price_cents"], b["stock"], b.get("subject") or "",
                b.get("sub_subject") or "", "yes" if b.get("category_id") else "no",
                b.get("cover_image_url") or "",
                "has_cover" if b.get("cover_image_url") else "no_cover_found",
            ])
    print(f"imported csv rows: {len(imported)}")

    # --- held-for-review list -------------------------------------------
    books = fetch_books()
    result = analyse(raw, books, cats, resolved)

    p = DOCS / "stock-books-held-for-review.csv"
    with p.open("w", encoding="utf-8", newline="") as handle:
        w = csv.writer(handle)
        w.writerow(["group", "isbn", "isbn_status", "title", "author", "publisher",
                    "code", "csv_rows", "shelf_slug", "reason"])
        for e in result["group_b"]:
            w.writerow(["B low-confidence", e.get("isbn") or e["isbn_raw"],
                        e["isbn_status"], e["title"], e["author"], e["publisher"],
                        e["code"], ";".join(map(str, e["csv_lines"])),
                        ";".join(sorted(e["slugs"])),
                        "invalid or missing ISBN: match would rest on title+author only"])
        for e in result["all_missing"]:
            if e["school"]:
                w.writerow(["School excluded", e.get("isbn") or e["isbn_raw"],
                            e["isbn_status"], e["title"], e["author"], e["publisher"],
                            e["code"], ";".join(map(str, e["csv_lines"])),
                            ";".join(sorted(e["slugs"])),
                            "Books for School section: excluded by instruction"])
        for e in result["unmapped"]:
            w.writerow(["unmapped category", e.get("isbn") or e["isbn_raw"],
                        e["isbn_status"], e["title"], e["author"], e["publisher"],
                        e["code"], ";".join(map(str, e["csv_lines"])), "",
                        "no existing category matches this shelf"])
    held = len(result["group_b"]) + len(result["all_missing"]) - len(result["group_a"]) \
        - len(result["group_b"]) + len(result["unmapped"])
    print(f"held-for-review csv written "
          f"(groupB={len(result['group_b'])}, school="
          f"{sum(1 for e in result['all_missing'] if e['school'])}, "
          f"unmapped={len(result['unmapped'])})")


if __name__ == "__main__":
    main()
