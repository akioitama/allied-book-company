"""Read-only: confirm a book still appears in search results (where the report
says the user found it), and that its slug resolves to a DB row.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.services.cover_import.store import Store  # noqa: E402


async def main() -> int:
    base = settings.supabase_url.rstrip("/")
    key = settings.supabase_service_role_key
    headers = {"apikey": key, "Authorization": f"Bearer {key}"}

    async with httpx.AsyncClient(timeout=90, headers=headers) as c:
        store = Store(c)
        # The search the frontend runs: title/author/isbn ilike on "robotics".
        r = await c.get(
            f"{base}/rest/v1/books",
            params={
                "select": "id,slug,title,is_active",
                "or": "(title.ilike.*robotics*,author.ilike.*robotics*,isbn.ilike.*robotics*)",
            },
        )
        rows = r.json()
        print(f"search 'robotics' -> {len(rows)} rows")
        for row in rows:
            mark = "  <-- REPORTED BOOK" if "MECHANICS AND CONTROL 4TH ED" in row["title"].upper() else ""
            print(f"   {row['slug'][:70]}{mark}")

        target = "introduction-to-robotics-mechanics-and-control-4th-ed-k0201"
        hit = [x for x in rows if x["slug"] == target]
        print(f"\nreported slug present in search: {bool(hit)}")
        row = await store.select_one("books", {"select": "id,slug,is_active",
                                               "slug": f"eq.{target}"})
        print(f"slug resolves in DB           : {bool(row)}  (active={row.get('is_active') if row else None})")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
