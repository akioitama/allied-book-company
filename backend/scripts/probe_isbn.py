"""Look up catalogue rows for an ISBN and report ISBN validity.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.probe_isbn 9789672864202

Read-only: lists what the database holds for the ISBN, whether the checksum is
valid, and which stock CODE (metadata->>'sku') each row carries.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.services.cover_import.store import BOOKS_TABLE, Store  # noqa: E402
from app.services.cover_import.validate import (  # noqa: E402
    clean_isbn,
    isbn_checksum_ok,
    isbn10_from_isbn13,
)


async def main(isbn: str) -> int:
    cleaned = clean_isbn(isbn)
    print(f"input          : {isbn}")
    print(f"cleaned        : {cleaned}")
    print(f"checksum valid : {isbn_checksum_ok(cleaned or '')}")
    if cleaned and len(cleaned) == 13:
        print(f"as ISBN-10     : {isbn10_from_isbn13(cleaned)}")

    async with httpx.AsyncClient(timeout=40) as client:
        store = Store(client)
        rows = await store.select(
            BOOKS_TABLE,
            {
                "select": "id,slug,title,author,isbn,isbn13,cover_image_url,cover_source,metadata",
                "or": f"(isbn.eq.{cleaned},isbn13.eq.{cleaned})",
                "limit": "10",
            },
        )
        # Also try a loose match so a differently-formatted ISBN is not missed.
        if not rows:
            rows = await store.select(
                BOOKS_TABLE,
                {
                    "select": "id,slug,title,author,isbn,isbn13,cover_image_url,cover_source,metadata",
                    "or": f"(isbn.ilike.%{cleaned}%,isbn13.ilike.%{cleaned}%)",
                    "limit": "10",
                },
            )
            if rows:
                print("\n(loose ilike match)")
        print(f"\nrows found     : {len(rows)}")
        for row in rows:
            meta = row.get("metadata") or {}
            print(
                json.dumps(
                    {
                        "id": row.get("id"),
                        "sku": meta.get("sku"),
                        "title": row.get("title"),
                        "author": row.get("author"),
                        "isbn": row.get("isbn"),
                        "isbn13": row.get("isbn13"),
                        "cover_source": row.get("cover_source"),
                        "cover_image_url": (row.get("cover_image_url") or "")[-60:],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "9789672864202")))
