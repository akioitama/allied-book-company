"""Set stock = 5 for every book currently at exactly 0 (READ-ONLY preview + apply).

Only touches `books.stock`, and only rows where `stock = 0` exactly.
NULL and negative values are excluded by the filter, not by guesswork.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.set_zero_stock_to_five            # dry run
    .venv\\Scripts\\python.exe -m scripts.set_zero_stock_to_five --apply    # real update

`--ids <state.json>` narrows the target set to the ids recorded in an import
state file (the `inserted` map), so a follow-up stock lift can touch only the
rows that import wrote and nothing else.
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


def fetch_zero_stock(client, only_ids: set[str] | None = None) -> list[dict]:
    rows: list[dict] = []
    page = 0
    while True:
        query = client.table("books").select("id,slug,title,isbn,stock").eq("stock", 0)
        if only_ids:
            query = query.in_("id", sorted(only_ids))
        batch = (
            query.order("id")
            .range(page * 1000, page * 1000 + 999)
            .execute()
            .data
        )
        rows.extend(batch)
        if len(batch) < 1000:
            break
        page += 1
    return rows


def ids_from_state(path: str) -> set[str]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {
        str(record["id"])
        for record in (data.get("inserted") or {}).values()
        if isinstance(record, dict) and record.get("id")
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="perform the update")
    parser.add_argument(
        "--ids",
        help="import state JSON; restrict the update to the ids it recorded",
    )
    args = parser.parse_args()

    from supabase import create_client

    client = create_client(settings.supabase_url, settings.supabase_service_role_key)

    only_ids = ids_from_state(args.ids) if args.ids else None
    if only_ids is not None:
        print(f"restricted to ids from state file: {len(only_ids)}")
    # With a restriction the global counts are informational only.

    before = counts(client)
    print("BEFORE:")
    for k, v in before.items():
        print(f"  {k:9s} {v}")

    targets = fetch_zero_stock(client, only_ids)
    print(f"\nzero-stock rows to update: {len(targets)}")

    # Backup the exact rows being changed. A restricted run writes its own file
    # so it can never overwrite the record of the full-catalogue run.
    backup = BACKUP if only_ids is None else BACKUP.with_name(
        f"{BACKUP.stem}-restricted{BACKUP.suffix}"
    )
    backup.parent.mkdir(parents=True, exist_ok=True)
    with backup.open("w", encoding="utf-8", newline="") as handle:
        w = csv.DictWriter(
            handle,
            fieldnames=["id", "slug", "title", "isbn", "stock_before"],
            extrasaction="ignore",
        )
        w.writeheader()
        for r in targets:
            w.writerow({**r, "stock_before": r["stock"]})
    print(f"backup written: {backup}")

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

    result_path = DOCS / (
        ".zero-stock-result.json" if only_ids is None else ".zero-stock-result-restricted.json"
    )
    result_path.write_text(
        json.dumps(
            {"before": before, "after": after, "api_updated": updated,
             "failed": failed, "targets": len(targets)},
            indent=2,
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
