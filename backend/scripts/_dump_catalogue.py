"""Dump the catalogue (read-only) to a compact TSV for local matching work.

    cd backend
    .venv\\Scripts\\python.exe -m scripts._dump_catalogue
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import BookLookup

OUT = Path(__file__).resolve().parents[2] / "docs" / ".catalogue-dump.tsv"


async def main() -> int:
    async with httpx.AsyncClient(timeout=120) as client:
        books = await BookLookup(client).all_books()
    lines = ["id\tsku\ttitle\tauthor\tisbn\tisbn13\tcover_source\tcover_image_url"]
    for book in sorted(books, key=lambda b: (b.get("title") or "").upper()):
        lines.append(
            "\t".join(
                [
                    book["id"],
                    str((book.get("metadata") or {}).get("sku") or ""),
                    (book.get("title") or "").replace("\t", " "),
                    (book.get("author") or "").replace("\t", " "),
                    book.get("isbn") or "",
                    book.get("isbn13") or "",
                    book.get("cover_source") or "",
                    book.get("cover_image_url") or "",
                ]
            )
        )
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"{len(books)} rows -> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
