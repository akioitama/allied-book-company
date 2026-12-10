"""List live slugs for targeted checks (no ISBN, most categories)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app.services.cover_import.store import Store  # noqa: E402


async def main() -> int:
    async with httpx.AsyncClient(
        timeout=120, headers={"User-Agent": "AlliedBookCoAudit/1.0"}
    ) as client:
        store = Store(client)

        no_isbn = await store.select(
            "books", {"select": "slug,title", "isbn": "is.null", "limit": "3"}
        )
        print("no ISBN:")
        for b in no_isbn:
            print(f"   {b['slug']}")

        links, off = [], 0
        while True:
            page = await store.select(
                "book_categories",
                {"select": "book_id", "order": "book_id", "limit": "1000", "offset": str(off)},
            )
            links += page
            if len(page) < 1000:
                break
            off += len(page)
        counts: dict[str, int] = {}
        for l in links:
            counts[l["book_id"]] = counts.get(l["book_id"], 0) + 1
        print("\nmost categories:")
        for bid, n in sorted(counts.items(), key=lambda kv: -kv[1])[:3]:
            row = await store.select_one(
                "books", {"select": "slug,title", "id": f"eq.{bid}"}
            )
            if row:
                print(f"   {n} cats  {row['slug']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
