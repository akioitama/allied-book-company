"""Set stock = 5 for the two meat-science records (L0002, L0003).

Client instruction: give these two books 5 stocks —

* An Introductory Text on Meat Processing (L0003)
* A Laboratory Manual for Meat Science & Technology (L0002)

    cd backend
    .venv\\Scripts\\python.exe -m scripts.set_meat_science_books_stock           # dry run
    .venv\\Scripts\\python.exe -m scripts.set_meat_science_books_stock --apply   # write

The same guarded engine as `scripts/set_food_nutrition_books_stock.py` is used
(imported, not copied), so the behaviour is identical: only these two ids, one
row per statement, the write guarded on `stock = 0` + `created_at` (both are at
0 and were created by the meat-science task on 2026-12-17), `only the `stock`
column in the payload, and every write read back.

Progress is checkpointed to `docs/.meat-science-books-stock-state.json`.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from scripts.set_food_nutrition_books_stock import run_stock  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "docs" / ".meat-science-books-stock-state.json"

TARGET_STOCK = 5
# The two rows created by `scripts/add_meat_science_books.py` (verified live by
# CODE; the ids are recorded so a wrong row can never be written).
TARGETS: list[dict[str, str]] = [
    {"code": "L0002", "id": "de46ef15-6526-4da2-bdb8-73f69ad25a90"},
    {"code": "L0003", "id": "72abf058-b517-4b78-87b4-8761d487e3bc"},
]
# Only rows created by that task may be touched (their first write was then).
MIN_CREATED_AT = "2026-12-17T22:20"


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
            label="two meat-science records",
            apply=args.apply,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="really write stock = 5")
    parser.add_argument("--verify", action="store_true", help="read back only (the default)")
    raise SystemExit(asyncio.run(main(parser.parse_args())))
