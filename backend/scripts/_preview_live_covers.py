"""Download the live cover of given book ids to `docs/.cover-previews` (read-only).

    cd backend
    .venv\\Scripts\\python.exe -m scripts._preview_live_covers <book-id> [<book-id> ...]
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import Store

OUT = Path(__file__).resolve().parents[2] / "docs" / ".cover-previews"


async def main(book_ids: list[str]) -> int:
    OUT.mkdir(exist_ok=True)
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
        store = Store(client)
        for book_id in book_ids:
            row = await store.get_live_cover(book_id)
            if not row:
                print(f"{book_id}: not found")
                continue
            url = row.get("cover_image_url")
            print(f"{book_id} | {row.get('title')} | {row.get('author')} | src={row.get('cover_source')}")
            if not url:
                print("   (no cover url)")
                continue
            res = await client.get(url)
            suffix = url.rsplit(".", 1)[-1].split("?")[0][:5] or "jpg"
            path = OUT / f"{book_id}.{suffix}"
            path.write_bytes(res.content)
            print(f"   HTTP {res.status_code} {len(res.content) // 1024} KB -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1:])))
