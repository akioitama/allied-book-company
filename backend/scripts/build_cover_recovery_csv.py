"""Build the 14-column stock-sheet CSV the existing cover-import job expects.

Input : docs/stock-books-imported.csv  (the 820 books from the stock import)
Source: original stock sheet, for CATEGORY/SUBJECT/PRICE etc.
Output: docs/.cover-recovery-phase1.csv

Only the 820 target ISBNs are written, so the job cannot touch other books.
WEB LINK is deliberately blank for all rows so the job falls back to an
ISBN-only Amazon.com search (no Amazon UK links are ever supplied).
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"

HEADERS = ["CATEGORY", "SUBJECT", "CODE", "ISBN", "AUTHOR", "TITLE", "BINDING",
           "YEAR", "PUBLISHERS", "CUR", "LIST PRICE", "CONVERSION", "QTY",
           "WEB LINK"]


def main() -> None:
    stock_csv = Path(sys.argv[1])
    imported_csv = DOCS / "stock-books-imported.csv"
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else DOCS / ".cover-recovery-phase1.csv"

    targets = {r["isbn"]: r for r in csv.DictReader(imported_csv.open(encoding="utf-8"))}
    print(f"target books: {len(targets)}")

    with stock_csv.open(encoding="utf-8-sig", newline="") as handle:
        stock_rows = list(csv.DictReader(handle))

    by_isbn: dict[str, dict] = {}
    for r in stock_rows:
        isbn = (r.get("ISBN") or "").strip()
        if isbn and isbn not in by_isbn:
            by_isbn[isbn] = r

    # Production records carry the authoritative ISBN and CODE; the stock sheet
    # is only a secondary source for price/binding detail.
    from app.core.config import settings
    from supabase import create_client

    client = create_client(settings.supabase_url, settings.supabase_service_role_key)
    prod: dict[str, dict] = {}
    isbns = sorted(targets)
    for i in range(0, len(isbns), 200):
        chunk = isbns[i : i + 200]
        rows = (
            client.table("books")
            .select("id,isbn,title,author,metadata")
            .in_("isbn", chunk)
            .execute()
            .data
        )
        for r in rows:
            prod[r["isbn"]] = r

    written = 0
    missing_source = []
    with out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADERS)
        for isbn, book in sorted(targets.items()):
            src = by_isbn.get(isbn, {})
            if isbn not in by_isbn:
                missing_source.append(isbn)
            rec = prod.get(isbn, {})
            meta = rec.get("metadata") or {}
            writer.writerow([
                (src.get("CATEGORY") or "").strip(),
                (src.get("SUBJECT") or "").strip(),
                (meta.get("code") or src.get("CODE") or "").strip(),
                isbn,
                rec.get("author") or book.get("author") or "",
                rec.get("title") or book.get("title") or "",
                (src.get("BINDING") or "").strip(),
                (src.get("YEAR") or "").strip(),
                (src.get("PUBLISHERS") or "").strip(),
                (src.get("CUR") or "").strip(),
                (src.get("LIST PRICE") or "").strip(),
                (src.get("CONVERSION") or "").strip(),
                (src.get("QTY") or "").strip(),
                "",  # WEB LINK blank -> ISBN-only Amazon.com search
            ])
            written += 1

    print(f"written: {written} rows -> {out}")
    print(f"rows resolved from production: {len(prod)}/{len(targets)}")
    if missing_source:
        print(f"note: {len(missing_source)} ISBNs absent from the stock sheet "
              f"(taken from production instead)")


if __name__ == "__main__":
    main()
