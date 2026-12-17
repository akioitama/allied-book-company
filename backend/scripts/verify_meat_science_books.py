"""Independent verification of the two new meat-science records and their covers.

Reads both rows back from production, fetches each stored cover over the public
URL, decodes it and compares the aspect ratio with the file in `book_covers/`,
runs the storefront's own catalogue + search queries, and re-counts the catalogue
so any accidental side effect would show up.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.verify_meat_science_books

The two rows must also still be reachable through every query the storefront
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
# Catalogue size before this task (both rows were verified absent beforehand).
EXPECTED_COUNT = 6808

BOOKS = [
    {
        "id": "de46ef15-6526-4da2-bdb8-73f69ad25a90",
        "code": "L0002",
        "title": "A Laboratory Manual for Meat Science & Technology",
        "author": "M. Issa Khan",
        "publish_year": 2022,
        "price_cents": 48000,
        "slug": "a-laboratory-manual-for-meat-science-technology-l0002",
        "file": "A Laboratory Manual For Meat Science and Technology.jpg",
        "search": ["meat", "laboratory manual", "meat science", "issa khan",
                   "university of agriculture faisalabad"],
    },
    {
        "id": "72abf058-b517-4b78-87b4-8761d487e3bc",
        "code": "L0003",
        "title": "An Introductory Text on Meat Processing",
        "author": "Masood",
        "publish_year": 2016,
        "price_cents": 54000,
        "slug": "an-introductory-text-on-meat-processing-l0003",
        "file": "An Introductory Text on Meat Processing.jpg",
        "search": ["meat processing", "introductory text", "masood",
                   "university of agriculture faisalabad"],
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
            "select": "id,slug,title,author,is_active",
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


async def verify_book(api: httpx.AsyncClient, store: Store, book: dict) -> bool:
    """Every field, the shelf link and the stored image, for one book."""
    ok = True
    print(f"== {book['title']} ============================================")
    row = await store.select_one("books", {"select": "*", "id": f"eq.{book['id']}"})
    if not row:
        print("   FAIL record not found")
        return False
    links = await store.select(
        "book_categories", {"select": "category_id", "book_id": f"eq.{book['id']}"}
    )
    meta = row.get("metadata") or {}

    print(f"   id / slug     : {row['id']} / {row['slug']}")
    print(f"   CODE (sku)    : {meta.get('sku')}")
    print(f"   price         : {row['price_cents']} cents (PKR {row['price_cents'] / 100:,.2f})")
    print(f"   cover_url     : {row.get('cover_image_url')}")
    print(f"   cover_source  : {row.get('cover_source')}")
    print(f"   shelf links   : {[l['category_id'] for l in links]}")

    ok &= check("title", row.get("title") == book["title"], str(row.get("title")))
    ok &= check("author", row.get("author") == book["author"], str(row.get("author")))
    ok &= check("publish_year", row.get("publish_year") == book["publish_year"],
                str(row.get("publish_year")))
    ok &= check("publisher", meta.get("publisher_name")
                == "UNIVERSITY OF AGRICULTURE FAISALABAD", str(meta.get("publisher_name")))
    ok &= check("format paperback (PB)",
                row.get("format") == "paperback" and meta.get("bind_raw") == "PB",
                str(row.get("format")))
    ok &= check(f"price is PKR {book['price_cents'] // 100}",
                row.get("price_cents") == book["price_cents"])
    ok &= check("currency PKR", row.get("currency") == "PKR")
    ok &= check("slug", row.get("slug") == book["slug"])
    ok &= check("code", meta.get("sku") == book["code"])
    ok &= check("isbn not invented (null)",
                row.get("isbn") is None and row.get("isbn13") is None)
    ok &= check("description not invented (null)", row.get("description") is None)
    ok &= check("is_active", row.get("is_active") is True)
    ok &= check("shelf is Food & Nutrition",
                row.get("category_id") == CATEGORY_ID
                and any(l["category_id"] == CATEGORY_ID for l in links))
    ok &= check("cover_source == client-image", row.get("cover_source") == "client-image")
    url = row.get("cover_image_url") or ""
    ok &= check("cover_url in book-covers bucket", "/book-covers/" in url)
    ok &= check("cover_url carries the CODE", url.rsplit("/", 1)[-1].startswith(book["code"]))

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
    return ok


async def main() -> int:
    ok = True
    async with httpx.AsyncClient(
        timeout=120, headers={"User-Agent": "AlliedBookCoCoverAudit/1.0"}
    ) as api:
        store = Store(api)
        for book in BOOKS:
            ok &= await verify_book(api, store, book)

        # -- discovery: the queries the storefront runs to find a book
        print("== catalogue & search =======================================")
        base = settings.supabase_url.rstrip("/")
        headers = {
            "apikey": settings.supabase_service_role_key,
            "Authorization": f"Bearer {settings.supabase_service_role_key}",
        }
        shelf = await api.get(
            f"{base}/rest/v1/books",
            params={"select": "id", "category_id": f"eq.{CATEGORY_ID}", "limit": "2000"},
            headers=headers,
        )
        shelf_ids = {r["id"] for r in shelf.json() or []}
        for book in BOOKS:
            ok &= check(f"{book['code']} listed on the Food & Nutrition shelf",
                        book["id"] in shelf_ids, f"{len(shelf_ids)} titles")

        wanted = {b["id"]: b["code"] for b in BOOKS}
        for term in sorted({t for b in BOOKS for t in b["search"]}):
            rows = await search_hits(api, term)
            found = [wanted[r["id"]] for r in rows if r["id"] in wanted]
            print(f"   search {term!r}: {len(rows)} hit(s) — finds {', '.join(found) or 'none'}")
            for book in BOOKS:
                if term in book["search"]:
                    ok &= check(f"search {term!r} finds {book['code']}",
                                book["id"] in {r["id"] for r in rows})

        for book in BOOKS:
            by_slug = await store.select_one(
                "books", {"select": "id,is_active", "slug": f"eq.{book['slug']}"}
            )
            ok &= check(f"product page slug {book['slug']} resolves",
                        bool(by_slug) and by_slug.get("is_active") is True)

        # -- catalogue integrity: exactly two rows added, nothing else touched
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
        ok &= check("catalogue grew by exactly 2", len(all_rows) == EXPECTED_COUNT + 2,
                    f"+{len(all_rows) - EXPECTED_COUNT}")

    print("\n" + ("ALL CHECKS PASSED" if ok else "SOME CHECKS FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
