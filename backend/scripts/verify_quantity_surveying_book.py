"""Independent verification of the new Quantity Surveying (Civil) record.

Reads the row back from production, fetches the stored cover over the public
URL, decodes it, and re-counts the catalogue so any accidental side effect
would show up.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.verify_quantity_surveying_book
"""

from __future__ import annotations

import asyncio
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
from PIL import Image  # noqa: E402

from app.services.cover_import.store import Store  # noqa: E402

BOOK_ID = "5a0e9453-0a11-442b-b666-a12828b8d61f"
CODE = "L0001"
EXPECTED_COUNT = 6807  # catalogue size before this one authorised insert


async def main() -> int:
    ok = True
    async with httpx.AsyncClient(timeout=90, headers={"User-Agent": "AlliedBookCoCoverAudit/1.0"}) as c:
        store = Store(c)

        row = await store.select_one("books", {"select": "*", "id": f"eq.{BOOK_ID}"})
        print("== record ====================================================")
        if not row:
            print("   FAIL record not found")
            return 1
        print(f"   id            : {row['id']}")
        print(f"   title         : {row['title']}")
        print(f"   author        : {row['author']}")
        print(f"   slug          : {row['slug']}")
        print(f"   CODE (sku)    : {(row.get('metadata') or {}).get('sku')}")
        print(f"   isbn / isbn13 : {row.get('isbn')!r} / {row.get('isbn13')!r}")
        print(f"   price         : {row['price_cents']} cents  (PKR {row['price_cents']/100:,.2f})")
        print(f"   currency      : {row.get('currency')}")
        print(f"   stock         : {row.get('stock')}")
        print(f"   subject       : {row.get('subject')} / {row.get('sub_subject')}")
        print(f"   category_id   : {row.get('category_id')}")
        print(f"   format        : {row.get('format')}   is_active: {row.get('is_active')}")
        print(f"   cover_source  : {row.get('cover_source')}")
        print(f"   cover_url     : {row.get('cover_image_url')}")

        # -- the checks the task asks for
        print("\n== checks ====================================================")
        checks = [
            ("code is L0001", (row.get("metadata") or {}).get("sku") == CODE),
            ("cover_source == client-image", row.get("cover_source") == "client-image"),
            ("cover_image_url in book-covers", "/book-covers/" in (row.get("cover_image_url") or "")),
            ("price is PKR 1,000", row.get("price_cents") == 100000),
            ("isbn not invented (null)", row.get("isbn") is None and row.get("isbn13") is None),
            ("is_active", row.get("is_active") is True),
        ]
        for label, passed in checks:
            print(f"   [{'PASS' if passed else 'FAIL'}] {label}")
            ok &= bool(passed)

        # -- the stored image really serves and decodes
        url = row.get("cover_image_url") or ""
        print("\n== cover over the public URL =================================")
        res = await c.get(url)
        print(f"   HTTP          : {res.status_code}")
        print(f"   content-type  : {res.headers.get('content-type')}")
        print(f"   bytes         : {len(res.content):,}")
        try:
            with Image.open(io.BytesIO(res.content)) as img:
                img.load()
                print(f"   decoded       : {img.format} {img.size[0]}x{img.size[1]} mode={img.mode}")
            decoded = True
        except Exception as exc:  # noqa: BLE001
            print(f"   decoded       : FAILED ({type(exc).__name__}: {exc})")
            decoded = False
        ok &= res.status_code == 200 and decoded

        # -- the catalogue moved by exactly one, and nothing else was touched
        print("\n== catalogue integrity =======================================")
        all_rows, off = [], 0
        while True:
            page = await store.select("books", {"select": "id,metadata", "order": "id",
                                               "limit": "1000", "offset": str(off)})
            all_rows += page
            if len(page) < 1000:
                break
            off += len(page)
        print(f"   books before  : {EXPECTED_COUNT}")
        print(f"   books after   : {len(all_rows)}")
        print(f"   difference    : +{len(all_rows) - EXPECTED_COUNT}")
        ok &= len(all_rows) == EXPECTED_COUNT + 1

        dupes = {}
        for r in all_rows:
            sku = (r.get("metadata") or {}).get("sku")
            if sku:
                dupes[sku] = dupes.get(sku, 0) + 1
        collided = {k: v for k, v in dupes.items() if v > 1}
        # Two CODE collisions (I6648, J2077) pre-date this task: each is a pair of
        # same-title rows created 2026-07-29 and 2026-12-02. They are reported, not
        # fixed here — this task is authorised to create exactly one record.
        pre_existing = {"I6648", "J2077"}
        print(f"   duplicate CODEs: {len(collided)} {sorted(collided) if collided else ''}")
        print(f"   of which pre-existing (not from this task): {sorted(collided) == sorted(pre_existing)}")
        print(f"   this task's CODE {CODE} rows: {dupes.get(CODE, 0)}")
        ok &= dupes.get(CODE) == 1
        ok &= set(collided) <= pre_existing

    print("\n" + ("ALL CHECKS PASSED" if ok else "SOME CHECKS FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
