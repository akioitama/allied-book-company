"""Independent verification of the three new food/nutrition records and their covers.

Reads every row back from production, fetches each stored cover over the public
URL, decodes it and compares the dimensions with the file in `book_covers/`,
runs the storefront's own catalogue + search queries, and re-counts the
catalogue so any accidental side effect would show up.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.verify_food_nutrition_books

The three rows must also still be reachable through every query the storefront
uses to show a book, which is what "found through the catalogue and search"
means here:

* the shop grid + shelf filter (`queryBooks` with a category id)
* keyword search (`listBooks` / `searchBooksSuggest`)
* the product page (`getBookBySlug`)
"""

from __future__ import annotations

import asyncio
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
from PIL import Image  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.services.cover_import.store import Store  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "book_covers"
# Catalogue size before this task (both new rows were verified absent beforehand).
EXPECTED_COUNT = 6810
# Existing rows that must still read back exactly as before (nothing modified).
# The two rows this task did not touch before (last written by earlier runs)
# must keep their exact `updated_at`. L0002/L0003 were written by the previous
# task after its recorded timestamps, so their untouched state is proven by an
# identical cover plus a `cover_checked_at` that predates this task.
UNTOUCHED = {
    # L0002 / L0003 — the previous task's records
    "de46ef15-6526-4da2-bdb8-73f69ad25a90": {
        "title": "A Laboratory Manual for Meat Science & Technology",
        "cover_image_url": "https://dlhcpuzfgwwcvqgahprm.supabase.co/storage/v1/object/"
                           "public/book-covers/L0002_noisbn_client-image.jpg",
        "cover_source": "client-image",
        "cover_checked_at": "2026-12-17T22:26:36.243983+00:00",
    },
    "72abf058-b517-4b78-87b4-8761d487e3bc": {
        "title": "An Introductory Text on Meat Processing",
        "cover_image_url": "https://dlhcpuzfgwwcvqgahprm.supabase.co/storage/v1/object/"
                           "public/book-covers/L0003_noisbn_client-image.jpg",
        "cover_source": "client-image",
        "cover_checked_at": "2026-12-17T22:26:38.778775+00:00",
    },
    # the existing Unitech / AWAN food titles that share this publisher
    "e342781e-9b86-4f19-bfdc-b82174de3d3f": {
        "title": "MICROBIOLOGY MANUAL",
        "cover_image_url": "https://dlhcpuzfgwwcvqgahprm.supabase.co/storage/v1/object/"
                           "public/book-covers/F8108_9789698543617_client-image.jpg",
        "cover_source": "client-image",
        "updated_at": "2026-12-17T21:54:56.918465+00:00",
    },
    "a4434133-bf29-45cf-a192-bd7e88eeccc9": {
        "title": "FOOD PLANT LAYOUT & SANITATION 3RD ED",
        "cover_image_url": "https://dlhcpuzfgwwcvqgahprm.supabase.co/storage/v1/object/"
                           "public/book-covers/I0092_9799698543662_client-image.jpg",
        "cover_source": "client-image",
        "updated_at": "2026-12-17T21:54:42.034114+00:00",
    },
}

BOOKS = [
    {
        "code": "L0004",
        "title": "Assessment of Nutritional Status",
        "author": "Allah Rakha",
        "isbn": "9789692310727",
        "publish_year": None,
        "price_cents": 100000,
        "publisher": "UNIVERSITY OF AGRICULTURE FAISALABAD",
        "slug": "assessment-of-nutritional-status-l0004",
        "file": "Assessment of Nutritional Status.jpg",
        "search": ["assessment of nutritional status", "allah rakha",
                   "university of agriculture faisalabad", "9789692310727"],
    },
    {
        "code": "L0005",
        "title": "Food Analysis Manual 5th Ed",
        "author": "Awan",
        "isbn": "9789698543600",
        "publish_year": 2020,
        "price_cents": 20000,
        "publisher": "UNITECH COMMUNICATION",
        "slug": "food-analysis-manual-5th-ed-l0005",
        "file": "Food Analysis Manual.jpg",
        "search": ["food analysis manual", "awan", "unitech communication", "9789698543600"],
    },
    {
        "code": "L0006",
        "title": "Fundamentals of Halal Foods",
        "author": "Awan",
        "isbn": "9789698543501",
        "publish_year": 2019,
        "price_cents": 50000,
        "publisher": "UNITECH COMMUNICATION",
        "slug": "fundamentals-of-halal-foods-l0006",
        "file": "Fundamentals of Halal Foods.jpg",
        "search": ["fundamentals of halal foods", "halal", "awan", "9789698543501"],
    },
]

CATEGORY_ID = "21d46bf8-b0c3-493a-9d20-a0437fc9795c"


def check(label: str, passed: bool, detail: str = "") -> bool:
    print(f"   [{'PASS' if passed else 'FAIL'}] {label}{f'  ({detail})' if detail else ''}")
    return bool(passed)


async def search_hits(api: httpx.AsyncClient, q: str) -> list[dict]:
    """The storefront's keyword query (`queryBooks` when `q` is set)."""
    base = settings.supabase_url.rstrip("/")
    headers = {
        "apikey": settings.supabase_service_role_key,
        "Authorization": f"Bearer {settings.supabase_service_role_key}",
    }
    safe = q.replace("%", "").replace(",", " ")
    res = await api.get(
        f"{base}/rest/v1/books",
        params={
            "select": "id,slug,title,author,is_active,isbn",
            "or": "(" + ",".join([
                f"title.ilike.*{safe}*",
                f"author.ilike.*{safe}*",
                f"isbn.ilike.*{safe}*",
                f"metadata->>publisher_name.ilike.*{safe}*",
                f"metadata->>publisher.ilike.*{safe}*",
            ]) + ")",
            "limit": "1000",
        },
        headers=headers,
    )
    res.raise_for_status()
    return res.json() or []


async def verify_book(api: httpx.AsyncClient, store: Store, book: dict) -> tuple[bool, str]:
    """Every field, the shelf link and the stored image, for one book."""
    ok = True
    print(f"== {book['title']} ============================================")
    row = await store.select_one(
        "books",
        {"select": "*,metadata", "metadata->>sku": f"eq.{book['code']}", "limit": "1"},
    )
    if not row:
        print("   FAIL record not found (no book carries this CODE)")
        return False, ""
    links = await store.select(
        "book_categories", {"select": "category_id", "book_id": f"eq.{row['id']}"}
    )
    meta = row.get("metadata") or {}

    print(f"   id / slug     : {row['id']} / {row['slug']}")
    print(f"   CODE (sku)    : {meta.get('sku')}")
    print(f"   ISBN          : {row.get('isbn')} / {row.get('isbn13')}")
    print(f"   price         : {row['price_cents']} cents (PKR {row['price_cents'] / 100:,.2f})")
    print(f"   publish_year  : {row.get('publish_year')}")
    print(f"   cover_url     : {row.get('cover_image_url')}")
    print(f"   cover_source  : {row.get('cover_source')}")
    print(f"   shelf links   : {[l['category_id'] for l in links]}")

    ok &= check("title", row.get("title") == book["title"], str(row.get("title")))
    ok &= check("author", row.get("author") == book["author"], str(row.get("author")))
    ok &= check("publish_year",
                row.get("publish_year") == book["publish_year"],
                f"{row.get('publish_year')!r} (expected {book['publish_year']!r})")
    ok &= check("publisher", meta.get("publisher_name") == book["publisher"],
                str(meta.get("publisher_name")))
    ok &= check("format paperback (PB)",
                row.get("format") == "paperback" and meta.get("bind_raw") == "PB",
                str(row.get("format")))
    ok &= check(f"price is PKR {book['price_cents'] // 100}",
                row.get("price_cents") == book["price_cents"])
    ok &= check("currency PKR", row.get("currency") == "PKR")
    ok &= check("isbn / isbn13", row.get("isbn") == book["isbn"]
                and row.get("isbn13") == book["isbn"], str(row.get("isbn")))
    ok &= check("slug", row.get("slug") == book["slug"], str(row.get("slug")))
    ok &= check("code", meta.get("sku") == book["code"])
    ok &= check("description not invented (null)", row.get("description") is None)
    ok &= check("is_active", row.get("is_active") is True)
    ok &= check("shelf is Food & Nutrition",
                row.get("category_id") == CATEGORY_ID
                and any(l["category_id"] == CATEGORY_ID for l in links))
    ok &= check("cover_source == client-image", row.get("cover_source") == "client-image")
    url = row.get("cover_image_url") or ""
    ok &= check("cover_url in book-covers bucket", "/book-covers/" in url)
    ok &= check("cover_url carries the CODE and ISBN",
                url.rsplit("/", 1)[-1].startswith(f"{book['code']}_{book['isbn']}"))

    # -- the stored image really serves, decodes and keeps its proportions
    print("   -- cover over the public URL")
    res = await api.get(url)
    decoded = None
    if res.status_code == 200:
        try:
            with Image.open(io.BytesIO(res.content)) as img:
                img.load()
                decoded = (img.format, img.size, img.mode)
        except Exception as exc:  # noqa: BLE001
            print(f"      decode FAILED: {type(exc).__name__}: {exc}")
    with Image.open(SOURCE / book["file"]) as src:
        src_size = src.size
    ratio_src = round(src_size[0] / src_size[1], 3)
    ratio_got = round(decoded[1][0] / decoded[1][1], 3) if decoded else None
    print(f"      HTTP {res.status_code} · {res.headers.get('content-type')} · "
          f"{len(res.content):,} bytes · {decoded}")
    ok &= check("cover served as an image",
                res.status_code == 200
                and (res.headers.get("content-type") or "").startswith("image/"),
                str(res.status_code))
    ok &= check("cover decodes", decoded is not None)
    ok &= check("dimensions unchanged (no crop / resize)",
                decoded is not None and tuple(decoded[1]) == src_size,
                f"{src_size} -> {decoded[1] if decoded else None}")
    ok &= check("proportion preserved", ratio_got == ratio_src,
                f"source {ratio_src} vs published {ratio_got}")
    print()
    return ok, row["id"]


async def main() -> int:
    ok = True
    new_ids: dict[str, str] = {}
    async with httpx.AsyncClient(
        timeout=120, headers={"User-Agent": "AlliedBookCoCoverAudit/1.0"}
    ) as api:
        store = Store(api)
        for book in BOOKS:
            passed, book_id = await verify_book(api, store, book)
            ok &= passed
            if book_id:
                new_ids[book["code"]] = book_id

        # -- discovery: the queries the storefront runs to find a book
        print("== catalogue & search =======================================")
        base = settings.supabase_url.rstrip("/")
        headers = {
            "apikey": settings.supabase_service_role_key,
            "Authorization": f"Bearer {settings.supabase_service_role_key}",
        }
        shelf = await api.get(
            f"{base}/rest/v1/books",
            params={"select": "id,slug", "category_id": f"eq.{CATEGORY_ID}", "limit": "2000"},
            headers=headers,
        )
        shelf_rows = shelf.json() or []
        shelf_ids = {r["id"] for r in shelf_rows}
        for book in BOOKS:
            book_id = new_ids.get(book["code"])
            ok &= check(f"{book['code']} listed on the Food & Nutrition shelf",
                        bool(book_id) and book_id in shelf_ids, f"{len(shelf_ids)} titles")

        wanted = {bid: code for code, bid in new_ids.items()}
        for term in sorted({t for b in BOOKS for t in b["search"]}):
            rows = await search_hits(api, term)
            found = [wanted[r["id"]] for r in rows if r["id"] in wanted]
            print(f"   search {term!r}: {len(rows)} hit(s) — finds {', '.join(found) or 'none'}")
            for book in BOOKS:
                if term in book["search"] and book["code"] in new_ids:
                    ok &= check(f"search {term!r} finds {book['code']}",
                                new_ids[book["code"]] in {r["id"] for r in rows})

        for book in BOOKS:
            by_slug = await store.select_one(
                "books",
                {"select": "id,is_active", "slug": f"eq.{book['slug']}"},
            )
            ok &= check(f"product page slug {book['slug']} resolves",
                        bool(by_slug) and by_slug.get("is_active") is True)

        # -- catalogue integrity: exactly three rows added, nothing else touched
        print("\n== catalogue integrity ======================================")
        all_rows, offset = [], 0
        while True:
            page = await store.select(
                "books",
                {"select": "id", "order": "id", "limit": "1000", "offset": str(offset)},
            )
            all_rows += page
            if len(page) < 1000:
                break
            offset += len(page)
        print(f"   books before  : {EXPECTED_COUNT}")
        print(f"   books after   : {len(all_rows)}")
        ok &= check("catalogue grew by exactly 3", len(all_rows) == EXPECTED_COUNT + 3,
                    f"+{len(all_rows) - EXPECTED_COUNT}")

        for book_id, expected in UNTOUCHED.items():
            row = await store.select_one(
                "books",
                {"select": "id,title,cover_image_url,cover_source,cover_checked_at,updated_at",
                 "id": f"eq.{book_id}"},
            ) or {}
            stamp_ok = (
                row.get("updated_at") == expected["updated_at"]
                if "updated_at" in expected
                else str(row.get("cover_checked_at") or "") == expected["cover_checked_at"]
            )
            ok &= check(f"untouched {expected['title'][:38]}",
                        row.get("title") == expected["title"]
                        and row.get("cover_image_url") == expected["cover_image_url"]
                        and row.get("cover_source") == expected["cover_source"]
                        and stamp_ok,
                        f"updated_at {row.get('updated_at')} · "
                        f"cover_checked_at {row.get('cover_checked_at')}")

    print("\n" + ("ALL CHECKS PASSED" if ok else "SOME CHECKS FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
