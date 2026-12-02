"""Set stock = 5 for every book currently at exactly 0 (READ-ONLY preview + apply).

Only touches `books.stock`, and only rows where `stock = 0` exactly.
NULL and negative values are excluded by the filter, not by guesswork.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.set_zero_stock_to_five            # dry run
    .venv\\Scripts\\python.exe -m scripts.set_zero_stock_to_five --apply    # real update
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402

DOCS = Path(__file__).resolve().parents[2] / "docs"
BACKUP = DOCS / "zero-stock-before-update.csv"
BATCH = 100


def counts(client) -> dict[str, int]:
    """Exact counts. Each filter is applied to its own fresh query object."""
    def exact(table: str, apply=None) -> int:
        query = client.table(table).select("id", count="exact")
        if apply is not None:
            query = apply(query)
        return query.limit(1).execute().count

    return {
        "total": exact("books"),
        "zero": exact("books", lambda q: q.eq("stock", 0)),
        "stock5": exact("books", lambda q: q.eq("stock", 5)),
        "positive": exact("books", lambda q: q.gt("stock", 0)),
        "null": exact("books", lambda q: q.is_("stock", "null")),
        "negative": exact("books", lambda q: q.lt("stock", 0)),
    }


def fetch_zero_stock(client) -> list[dict]:
    rows: list[dict] = []
    page = 0
    while True:
        batch = (
            client.table("books")
            .select("id,slug,title,isbn,stock")
            .eq("stock", 0)
            .order("id")
            .range(page * 1000, page * 1000 + 999)
            .execute()
            .data
        )
        rows.extend(batch)
        if len(batch) < 1000:
            break
        page += 1
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="perform the update")
    args = parser.parse_args()

    from supabase import create_client

    client = create_client(settings.supabase_url, settings.supabase_service_role_key)

    before = counts(client)
    print("BEFORE:")
    for k, v in before.items():
        print(f"  {k:9s} {v}")

    targets = fetch_zero_stock(client)
    print(f"\nzero-stock rows to update: {len(targets)}")

    # Backup the exact rows being changed.
    BACKUP.parent.mkdir(parents=True, exist_ok=True)
    with BACKUP.open("w", encoding="utf-8", newline="") as handle:
        w = csv.DictWriter(
            handle,
            fieldnames=["id", "slug", "title", "isbn", "stock_before"],
            extrasaction="ignore",
        )
        w.writeheader()
        for r in targets:
            w.writerow({**r, "stock_before": r["stock"]})
    print(f"backup written: {BACKUP}")

    if not args.apply:
        print("\nDRY RUN - nothing changed. Re-run with --apply.")
        (DOCS / ".zero-stock-plan.json").write_text(
            json.dumps({"before": before, "zero_count": len(targets)}, indent=2),
            encoding="utf-8",
        )
        return

    ids = [r["id"] for r in targets]
    updated = 0
    failed: list[tuple[str, str]] = []
    started = time.time()
    for i in range(0, len(ids), BATCH):
        chunk = ids[i : i + BATCH]
        try:
            res = (
                client.table("books")
                .update({"stock": 5})
                .eq("stock", 0)          # re-assert the filter per batch
                .in_("id", chunk)
                .execute()
            )
            updated += len(res.data or [])
            print(f"  {min(i + BATCH, len(ids))}/{len(ids)} updated={updated}")
        except Exception as exc:  # noqa: BLE001
            failed.append((str(i), f"{type(exc).__name__}: {exc}"))
            print(f"  batch {i} failed: {exc}")

    after = counts(client)
    print("\nAFTER:")
    for k, v in after.items():
        print(f"  {k:9s} {v}")
    print(f"\nupdated rows reported by API: {updated}")
    print(f"failed batches: {len(failed)}")
    print(f"elapsed: {time.time() - started:.1f}s")

    (DOCS / ".zero-stock-result.json").write_text(
        json.dumps(
            {"before": before, "after": after, "api_updated": updated,
             "failed": failed, "targets": len(targets)},
            indent=2,
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
