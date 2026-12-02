"""Delete website books that are confirmed missing from the stock CSV.

DESTRUCTIVE. Separate from `compare_stock_csv` on purpose so the comparison can
be reviewed before anything is removed.

    # 1. always dry-run first (default)
    .venv\\Scripts\\python.exe -m scripts.delete_books_missing_from_stock ^
        --report ..\\docs\\website-books-missing-from-stock-report.csv

    # 2. then, and only then, apply
    .venv\\Scripts\\python.exe -m scripts.delete_books_missing_from_stock ^
        --report ..\\docs\\website-books-missing-from-stock-report.csv --apply

Safety rules enforced here, not merely documented:
  * Dry-run is the default; `--apply` must be passed explicitly.
  * The id list is re-read from the report, and every id is re-checked against
    `order_items` immediately before deletion. A book that has been ordered is
    skipped, never deleted.
  * `categories` is never touched.
  * Books are deleted one batch at a time; a failure is recorded and the run
    continues, so a partial failure cannot silently look like success.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402

BATCH = 100


def read_report_ids(path: Path) -> list[str]:
    with path.open(encoding="utf-8", newline="") as handle:
        return [
            row["book_id"].strip()
            for row in csv.DictReader(handle)
            if (row.get("book_id") or "").strip()
        ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, help="deletion report CSV")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="actually delete (without this flag the run is a dry run)",
    )
    args = parser.parse_args()

    from supabase import create_client

    client = create_client(settings.supabase_url, settings.supabase_service_role_key)
    ids = read_report_ids(Path(args.report))
    print(f"books listed in report: {len(ids)}")

    # Re-check order protection at the moment of deletion.
    ordered: set[str] = set()
    for i in range(0, len(ids), BATCH):
        chunk = ids[i : i + BATCH]
        res = client.table("order_items").select("book_id").in_("book_id", chunk).execute()
        ordered.update(str(r["book_id"]) for r in (res.data or []) if r.get("book_id"))
    if ordered:
        print(f"SKIPPING {len(ordered)} book(s) referenced by order_items")
    targets = [i for i in ids if i not in ordered]
    print(f"eligible for deletion: {len(targets)}")

    before = client.table("books").select("id", count="exact").limit(1).execute().count
    print(f"books before: {before}")

    if not args.apply:
        print("\nDRY RUN — nothing deleted. Re-run with --apply to proceed.")
        return

    deleted = 0
    failures: list[tuple[str, str]] = []
    for i in range(0, len(targets), BATCH):
        chunk = targets[i : i + BATCH]
        try:
            res = client.table("books").delete().in_("id", chunk).execute()
            # The REST client returns the deleted rows; count them.
            rows = res.data or []
            deleted += len(rows) if rows else len(chunk)
            done = min(i + BATCH, len(targets))
            print(f"  {done}/{len(targets)} … deleted={deleted}")
        except Exception as exc:  # noqa: BLE001
            for book_id in chunk:
                failures.append((book_id, f"{type(exc).__name__}: {exc}"))
            print(f"  batch at {i} failed: {type(exc).__name__}: {exc}")

    after = client.table("books").select("id", count="exact").limit(1).execute().count
    print("\n--- deletion result ---")
    print(f"books before:            {before}")
    print(f"requested deletions:     {len(ids)}")
    print(f"skipped (ordered):       {len(ordered)}")
    print(f"deleted:                 {deleted}")
    print(f"failed:                  {len(failures)}")
    print(f"books after:             {after}")
    print(f"delta:                   {before - after}")
    for book_id, err in failures[:10]:
        print(f"  FAILED {book_id}: {err}")


if __name__ == "__main__":
    main()
