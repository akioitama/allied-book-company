"""Set stock = 6 for exactly the three food/nutrition records (L0004–L0006).

Client instruction: "for all the 3 books give each book 6 stocks".

    cd backend
    .venv\\Scripts\\python.exe -m scripts.set_food_nutrition_books_stock           # dry run
    .venv\\Scripts\\python.exe -m scripts.set_food_nutrition_books_stock --apply   # write
    .venv\\Scripts\\python.exe -m scripts.set_food_nutrition_books_stock --verify  # read back only

Why not `decrement_book_stock`: that function only ever *reduces* stock
(`p_quantity >= 1`, then `coalesce(stock, 0) - p_quantity`), so it cannot lift a
row from 0 to 6 — it rejects a negative argument (verified live: HTTP 400 /
22023). Raising stock is not an order, so this one-off script writes
`books.stock` directly with the **service-role key** (the only credential that
may write the table) and targets ONE row per statement.

Safety, because stock is production inventory:

* only the three ids below — the rows this task created, re-located by CODE
  and refused unless they still resolve to exactly that id;
* the write is guarded on `stock = 0` and `created_at >= 2026-12-18T20:55`, so a
  row that was already touched, sold or replaced is left alone and reported
  instead of overwritten;
* only the `stock` column is named in the payload; no other book is touched;
* every write is read back and must equal 6.

Progress is checkpointed to `docs/.food-nutrition-books-stock-state.json` so a
re-run reports "already at target" instead of writing again.

The same engine (with its own target list, target value and state file) is used
by `scripts/set_meat_science_books_stock.py` for L0002/L0003, so the guards stay
identical for every stock correction.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app.services.cover_import.store import Store  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "docs" / ".food-nutrition-books-stock-state.json"

TARGET_STOCK = 6
# The three rows created by `scripts/add_food_nutrition_books.py`. The ids are
# recorded so a wrong row can never be written; they are re-checked against the
# CODE before any write.
TARGETS: list[dict[str, str]] = [
    {"code": "L0004", "id": "4954b5ea-2674-45e5-be7c-e3a6d141e83c"},
    {"code": "L0005", "id": "09dc4b69-9f12-45d9-827f-da9d8e5559a0"},
    {"code": "L0006", "id": "5eafc98e-7458-4487-b2c9-37e3b98db2ba"},
]
# Only rows created by this task may be touched (their first write was then).
MIN_CREATED_AT = "2026-12-18T20:55"


def load_state(state_path: Path = STATE) -> dict:
    if state_path.exists():
        try:
            return json.loads(state_path.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {"books": {}}


def save_state(state: dict, state_path: Path = STATE) -> None:
    state_path.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")


async def confirm_targets(store: Store, targets: list[dict[str, str]]) -> None:
    """Prove each id still belongs to its CODE, and no other row carries it."""
    print("-- target check ------------------------------------------")
    for target in targets:
        rows = await store.select(
            "books",
            {"select": "id,title,stock,created_at,metadata->>sku",
             "metadata->>sku": f"eq.{target['code']}", "limit": "5"},
        )
        if len(rows) != 1 or rows[0]["id"] != target["id"]:
            raise SystemExit(
                f"FAIL {target['code']} does not resolve to exactly {target['id']} "
                f"(got {[r['id'] for r in rows]}) — nothing written"
            )
        print(f"   {target['code']} -> {rows[0]['id']} | {rows[0]['title']} | "
              f"stock {rows[0]['stock']} | created {rows[0]['created_at']}")


async def run_stock(
    api: httpx.AsyncClient,
    *,
    targets: list[dict[str, str]],
    target_stock: int,
    min_created_at: str,
    state_path: Path,
    label: str,
    apply: bool,
) -> int:
    """Dry-run (or write) `target_stock` for each guarded target, one row at a time."""
    state = load_state(state_path)
    store = Store(api)
    ok = True
    if apply:
        await confirm_targets(store, targets)

    print(f"-- stock {target_stock} for the {label} ------------------")
    for target in targets:
        before = await store.select_one(
            "books",
            {"select": "id,title,stock,created_at,updated_at", "id": f"eq.{target['id']}"},
        )
        if not before:
            print(f"   FAIL {target['code']}: record not found — skipped")
            ok = False
            continue
        print(f"{target['code']}  stock now {before['stock']}  | {before['title']}")
        if before["stock"] == target_stock:
            print("   already at target — nothing to write")
            state["books"][target["code"]] = {
                "id": target["id"], "previous_stock": before["stock"],
                "stock": target_stock, "result": "already-set",
            }
            save_state(state, state_path)
            continue
        if not apply:
            print(f"   --apply not given: would set stock to {target_stock} (guarded on stock = 0)")
            continue

        # One row, three guards: id, current value and record age.
        guard = await store.select(
            "books",
            {"select": "id", "id": f"eq.{target['id']}", "stock": "eq.0",
             "created_at": f"gte.{min_created_at}"},
        )
        if not guard:
            print("   REFUSED: stock is not 0 or the row predates this task — left alone")
            ok = False
            continue
        await store.patch("books", {"id": f"eq.{target['id']}"}, {"stock": target_stock})
        after = await store.select_one(
            "books", {"select": "id,stock,updated_at", "id": f"eq.{target['id']}"}
        ) or {}
        passed = after.get("stock") == target_stock
        print(f"   wrote -> stock {after.get('stock')}  [{'PASS' if passed else 'FAIL'}]")
        ok &= passed
        state["books"][target["code"]] = {
            "id": target["id"],
            "previous_stock": before["stock"],
            "stock": after.get("stock"),
            "updated_at": after.get("updated_at"),
            "result": "applied" if passed else "failed",
        }
        save_state(state, state_path)

    print("\n-- read back --------------------------------------------")
    for target in targets:
        row = await store.select_one(
            "books", {"select": "id,title,stock,is_active", "id": f"eq.{target['id']}"}
        ) or {}
        passed = row.get("stock") == target_stock and row.get("is_active") is True
        ok &= passed
        print(f"   [{'PASS' if passed else 'FAIL'}] {target['code']} "
              f"stock={row.get('stock')} active={row.get('is_active')} | {row.get('title')}")

    print("\n" + ("DONE" if ok else "SOME STEPS FAILED/REFUSED"))
    return 0 if ok else 1


async def main(args: argparse.Namespace) -> int:
    async with httpx.AsyncClient(
        timeout=60, headers={"User-Agent": "AlliedBookCoCoverAudit/1.0 (backend script)"}
    ) as api:
        return await run_stock(
            api,
            targets=TARGETS,
            target_stock=TARGET_STOCK,
            min_created_at=MIN_CREATED_AT,
            state_path=STATE,
            label="three new records",
            apply=args.apply,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="really write stock = 6")
    parser.add_argument("--verify", action="store_true", help="read back only (the default)")
    raise SystemExit(asyncio.run(main(parser.parse_args())))
