"""Print the live cover row for book ids (read-only), for target verification.

    cd backend
    .venv\\Scripts\\python.exe -m scripts._show_live_covers <book-id> [<book-id> ...]
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import Store
from app.services.cover_import.title_match import title_similarity

QUERY = Path(__file__).resolve().parents[2] / "docs" / ".book-covers-target-query.txt"


async def main(args: list[str]) -> int:
    # args: repeated groups "<book_id>|<file stem>"
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
        store = Store(client)
        lines = []
        for arg in args:
            book_id, _, stem = arg.partition("|")
            row = await store.get_live_cover(book_id)
            if not row:
                lines.append(f"MISSING {book_id} {stem}")
                continue
            meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
            url = row.get("cover_image_url") or ""
            key = url.rsplit("/", 1)[-1] if url else "(none)"
            lines.append(
                f"{book_id} sku={meta.get('sku')} isbn={row.get('isbn')}/{row.get('isbn13')} "
                f"src={row.get('cover_source')} key={key} sim={title_similarity(stem, row.get('title')):.2f}\n"
                f"    {row.get('title')} | {row.get('author')}"
            )
        text = "\n".join(lines)
        QUERY.write_text(text, encoding="utf-8")
        print(f"{len(args)} checked -> {QUERY}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1:])))
