"""Rebuild the deletion report CSV from the JSON backup taken before deleting.

The report is the audit trail of *what was removed*, so it must survive a later
re-run of `compare_stock_csv` (which, correctly, now finds nothing missing and
would otherwise overwrite this file with a header-only CSV).

    .venv\\Scripts\\python.exe -m scripts.rebuild_deletion_report

Reads  : docs/website-books-missing-from-stock-backup.json
Writes : docs/website-books-missing-from-stock-report.csv
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
BACKUP = DOCS / "website-books-missing-from-stock-backup.json"
REPORT = DOCS / "website-books-missing-from-stock-report.csv"

FIELDS = [
    "book_id", "slug", "title", "author", "isbn", "isbn13",
    "price_cents", "stock", "cover_image_url", "category_id",
    "status", "reason", "matched_csv_line", "match_detail",
]


def main() -> None:
    rows = json.loads(BACKUP.read_text(encoding="utf-8"))
    with REPORT.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "book_id": row.get("id", ""),
                    "slug": row.get("slug", ""),
                    "title": row.get("title", ""),
                    "author": row.get("author", ""),
                    "isbn": row.get("isbn", ""),
                    "isbn13": row.get("isbn13", ""),
                    "price_cents": row.get("price_cents", ""),
                    "stock": row.get("stock", ""),
                    "cover_image_url": row.get("cover_image_url", ""),
                    "category_id": row.get("category_id", ""),
                    "status": "missing_from_csv",
                    "reason": "ISBN present on website but absent from CSV",
                    "matched_csv_line": "",
                    "match_detail": "",
                }
            )
    print(f"rebuilt {REPORT} from {len(rows)} backup record(s)")


if __name__ == "__main__":
    main()
