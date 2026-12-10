"""Reproduce one specific book's product-page failure end-to-end (read-only).

Runs the same three lookups the page does and reports the RAW error of each, so
a book that fails for a reason OTHER than the long `in.()` shows itself.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.services.cover_import.store import Store  # noqa: E402

SLUGS = [
    "legacy-beyond-leadership-the-role-of-moral-authority-in-creating-sustainable-change-k1493",
    "history-of-punjabi-literature-j6292",
    "introduction-to-robotics-mechanics-and-control-4th-ed-k0201",
]


async def probe(c: httpx.AsyncClient, base: str, store: Store, slug: str) -> None:
    print(f"\n=== {slug[:70]} ===")
    row = await store.select_one("books", {"select": "id,title,category_id,metadata",
                                           "slug": f"eq.{slug}"})
    if not row:
        print("   no row")
        return
    print(f"   title: {row['title'][:60]}")
    print(f"   id   : {row['id']}")

    links = await store.select(
        "book_categories", {"select": "category_id", "book_id": f"eq.{row['id']}"}
    )
    cat_ids = sorted({l["category_id"] for l in links if l.get("category_id")})
    if not cat_ids and row.get("category_id"):
        cat_ids = [row["category_id"]]
    print(f"   cats : {len(cat_ids)}")

    r = await c.get(
        f"{base}/rest/v1/book_categories",
        params={"select": "book_id,category_id", "category_id": f"in.({','.join(cat_ids)})"},
    )
    print(f"   links query: {r.status_code}  rows={len(r.json()) if r.status_code < 400 else '-'}")

    cands = sorted({
        l["book_id"] for l in r.json() if l.get("book_id") and l["book_id"] != row["id"]
    }) if r.status_code < 400 else []
    print(f"   candidates : {len(cands)}")

    if cands:
        r2 = await c.get(
            f"{base}/rest/v1/books",
            params={"select": "id", "id": f"in.({','.join(cands)})"},
        )
        print(f"   books query: {r2.status_code}  url_len={len(str(r2.request.url))}"
              f"  {r2.text[:120] if r2.status_code >= 400 else ''}")


async def main() -> int:
    base = settings.supabase_url.rstrip("/")
    key = settings.supabase_service_role_key
    headers = {"apikey": key, "Authorization": f"Bearer {key}"}
    async with httpx.AsyncClient(timeout=120, headers=headers) as c:
        store = Store(c)
        for slug in SLUGS:
            await probe(c, base, store, slug)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
