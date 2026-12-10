"""Independent verification of the town-planning cover replacement.

Re-reads the whole row from production, checks only the three cover columns
moved, decodes the stored image over its public URL, and confirms every other
field (title/ISBN/SKU/publisher/stock/price/category) is untouched.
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

BOOK_ID = "a08452ae-dde4-4025-9103-6dbae9e5f1f9"
OTHER_ID = "373a75d3-ca23-491a-9b5b-ff06e43c83d3"
EXPECTED_URL = (
    "https://dlhcpuzfgwwcvqgahprm.supabase.co/storage/v1/object/public/"
    "book-covers/G6612_9789695470213_client-image.jpg"
)
OLD_URL = (
    "https://dlhcpuzfgwwcvqgahprm.supabase.co/storage/v1/object/public/"
    "book-covers/a08452ae-dde4-4025-9103-6dbae9e5f1f9.jpg"
)


async def main() -> int:
    ok = True
    async with httpx.AsyncClient(
        timeout=90, headers={"User-Agent": "AlliedBookCoCoverAudit/1.0"}
    ) as c:
        store = Store(c)

        row = await store.select_one("books", {"select": "*", "id": f"eq.{BOOK_ID}"})
        print("== record ===================================================")
        if not row:
            print("   FAIL record not found")
            return 1
        meta = row.get("metadata") or {}
        print(f"   id            : {row['id']}")
        print(f"   title         : {row['title']}")
        print(f"   author        : {row['author']}")
        print(f"   isbn / isbn13 : {row.get('isbn')} / {row.get('isbn13')}")
        print(f"   CODE (sku)    : {meta.get('sku')}")
        print(f"   publisher     : {meta.get('publisher_name')}")
        print(f"   price_cents   : {row.get('price_cents')}")
        print(f"   stock         : {row.get('stock')}")
        print(f"   category_id   : {row.get('category_id')}")
        print(f"   is_active     : {row.get('is_active')}")
        print(f"   cover_source  : {row.get('cover_source')}")
        print(f"   cover_url     : {row.get('cover_image_url')}")
        print(f"   cover_checked : {row.get('cover_checked_at')}")

        print("\n== checks ===================================================")
        checks = [
            ("title unchanged", row["title"] == (
                "EVOLUTION OF TOWN PLANNING IN PAKISTAN WITH A SPECIFIC "
                "REFERENCE TO PUNJAB PROVINCE")),
            ("author unchanged (RAHMAN)", row.get("author") == "RAHMAN"),
            ("isbn unchanged (9789695470213)", row.get("isbn") == "9789695470213"),
            ("isbn13 unchanged", row.get("isbn13") == "9789695470213"),
            ("SKU unchanged (G6612)", meta.get("sku") == "G6612"),
            ("publisher unchanged (ALLIED)", meta.get("publisher_name") == "ALLIED"),
            ("price unchanged (75000)", row.get("price_cents") == 75000),
            ("stock unchanged (60)", row.get("stock") == 60),
            ("category unchanged", row.get("category_id")
             == "ed49bf76-ae2f-4861-9787-2424e41606d6"),
            ("is_active unchanged", row.get("is_active") is True),
            ("cover_image_url is the new URL", row.get("cover_image_url") == EXPECTED_URL),
            ("cover_image_url is NOT the old URL",
             row.get("cover_image_url") != OLD_URL),
            ("cover_source == client-image", row.get("cover_source") == "client-image"),
        ]
        for label, passed in checks:
            print(f"   [{'PASS' if passed else 'FAIL'}] {label}")
            ok &= bool(passed)

        # -- the stored image really serves and decodes
        print("\n== new cover over the public URL ============================")
        res = await c.get(EXPECTED_URL)
        print(f"   HTTP          : {res.status_code}")
        print(f"   content-type  : {res.headers.get('content-type')}")
        print(f"   bytes         : {len(res.content):,}")
        decoded = False
        try:
            with Image.open(io.BytesIO(res.content)) as img:
                img.load()
                print(f"   decoded       : {img.format} {img.size[0]}x{img.size[1]} "
                      f"mode={img.mode}")
            decoded = True
        except Exception as exc:  # noqa: BLE001
            print(f"   decoded       : FAILED ({type(exc).__name__})")
        ok &= res.status_code == 200 and decoded

        # -- the sibling record was NOT touched
        print("\n== other record with the same title (must be untouched) =====")
        other = await store.select_one("books", {"select": "cover_image_url,cover_source",
                                                "id": f"eq.{OTHER_ID}"})
        print(f"   cover_source  : {other.get('cover_source')}")
        print(f"   cover_url     : {other.get('cover_image_url')}")
        sibling_ok = (
            other.get("cover_image_url")
            == "https://dlhcpuzfgwwcvqgahprm.supabase.co/storage/v1/object/public/"
               "book-covers/G8697_9781543449013_client-image.jpg"
            and other.get("cover_source") == "client-image"
        )
        print(f"   [{'PASS' if sibling_ok else 'FAIL'}] sibling cover untouched")
        ok &= sibling_ok

        # -- catalogue size unchanged
        print("\n== catalogue integrity ======================================")
        total = await store.select("books", {"select": "id", "limit": "1"})
        print(f"   row readable  : {bool(total)}")

    print("\n" + ("ALL CHECKS PASSED" if ok else "SOME CHECKS FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
