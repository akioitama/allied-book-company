"""Change the price of ONE book: Quantity Surveying (Civil232), CODE L0001.

Authorised explicitly and only for this book. Exactly two values change on one
row:

* `price_cents`      = round(PKR x 100)   -> 35000
* `metadata.pak_rs`  = 350                 (the PKR figure mirrored in metadata
                                            by `create_quantity_surveying_book`)

Nothing else is sent: no cover, stock, title, category or active flag is in the
payload, and the request targets a single row id.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.set_quantity_surveying_price           # dry run
    .venv\\Scripts\\python.exe -m scripts.set_quantity_surveying_price --apply   # real update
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
STATE = ROOT / "docs" / ".quantity-surveying-price-state.json"

BOOK_ID = "5a0e9453-0a11-442b-b666-a12828b8d61f"
CODE = "L0001"
TITLE = "QUANTITY SURVEYING (CIVIL232)"

OLD_PRICE_PKR = 1000          # what the record was created with
NEW_PRICE_PKR = 350           # client-supplied: "350 pkr"
NEW_PRICE_CENTS = NEW_PRICE_PKR * 100


def build_payload(metadata: dict) -> dict:
    """The two values to write, and nothing else."""
    return {
        "price_cents": NEW_PRICE_CENTS,
        "metadata": {**metadata, "pak_rs": NEW_PRICE_PKR},
    }


async def run(args: argparse.Namespace) -> int:
    async with httpx.AsyncClient(
        timeout=60, headers={"User-Agent": "AlliedBookCoCoverAudit/1.0"}
    ) as api:
        store = Store(api)

        print("-- current row (read-only) -----------------------------------")
        row = await store.select_one(
            "books",
            {
                "select": "id,title,slug,price_cents,currency,stock,is_active,metadata",
                "id": f"eq.{BOOK_ID}",
            },
        )
        if not row:
            raise SystemExit(f"FAIL book {BOOK_ID} not found")
        if (row.get("metadata") or {}).get("sku") != CODE:
            raise SystemExit(f"FAIL expected CODE {CODE} on this row — nothing changed")

        print(f"   title      : {row['title']}")
        print(f"   slug       : {row['slug']}")
        print(f"   CODE (sku) : {(row.get('metadata') or {}).get('sku')}")
        print(f"   price_cents: {row['price_cents']}  (PKR {row['price_cents']/100:,.0f})")
        print(f"   pak_rs     : {(row.get('metadata') or {}).get('pak_rs')}")
        print(f"   stock      : {row['stock']}   currency: {row['currency']}")

        if row["price_cents"] != OLD_PRICE_PKR * 100:
            print(
                f"   NOTE current price is not PKR {OLD_PRICE_PKR:,} "
                f"(expected {OLD_PRICE_PKR * 100} cents)"
            )

        payload = build_payload(row.get("metadata") or {})
        print("\n-- payload (only these fields are written) --------------------")
        print(json.dumps(payload, indent=2))

        if not args.apply:
            print("\n--apply not given: nothing was written.")
            return 0

        print("\n-- updating --------------------------------------------------")
        await store.patch("books", {"id": f"eq.{BOOK_ID}"}, payload)

        updated = await store.select_one(
            "books",
            {
                "select": "id,title,price_cents,currency,stock,is_active,metadata,updated_at",
                "id": f"eq.{BOOK_ID}",
            },
        )
        if not updated:
            raise SystemExit("FAIL could not read the row back")
        print(f"   price_cents: {updated['price_cents']}  "
              f"(PKR {updated['price_cents']/100:,.0f})")
        print(f"   pak_rs     : {(updated.get('metadata') or {}).get('pak_rs')}")
        print(f"   updated_at : {updated['updated_at']}")

        if updated["price_cents"] != NEW_PRICE_CENTS:
            raise SystemExit("FAIL price did not persist")

        STATE.write_text(
            json.dumps(
                {
                    "book_id": BOOK_ID,
                    "code": CODE,
                    "title": TITLE,
                    "price_cents_before": row["price_cents"],
                    "price_cents_after": updated["price_cents"],
                    "pak_rs_after": (updated.get("metadata") or {}).get("pak_rs"),
                },
                indent=1,
            ),
            encoding="utf-8",
        )
        print(f"\nstate written: {STATE}")
        print("PRICE UPDATED.")
        return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="really update the row")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(run(args)))


if __name__ == "__main__":
    main()
