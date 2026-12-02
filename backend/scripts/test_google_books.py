"""Google Books connection test — read-only, no image download, no writes.

    python -m scripts.test_google_books 9781292219929

Prints the volume metadata and cover URL for the ISBN, states whether the
returned ISBN exactly matches, and whether a cover image link exists. It never
downloads the image, never uploads, never touches the database, and never
prints the API key (only its length and last two characters).
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.services.cover_import.google_books import (  # noqa: E402
    GoogleBooksClient,
    GoogleBooksUnavailable,
)
from app.services.cover_import.matching import isbn_variants  # noqa: E402
from app.services.cover_import.validate import clean_isbn  # noqa: E402

DEFAULT_ISBN = "9781292219929"


def mask(key: str) -> str:
    if not key:
        return "(not set)"
    return f"{key[:4]}…{key[-2:]} ({len(key)} chars)"


async def main(isbn: str) -> int:
    print("1) Key loaded")
    key = settings.google_books_api_key or ""
    print(f"   GOOGLE_BOOKS_API_KEY: {'yes' if key else 'NO'}  {mask(key)}")
    print(f"   Google fallback enabled: {settings.cover_fallback_google_enabled}")
    if not key:
        print("   -> cannot call the API without a key")
        return 2

    print(f"\n2) Request  GET https://www.googleapis.com/books/v1/volumes?q=isbn:{isbn}")
    async with httpx.AsyncClient(timeout=30) as http:
        client = GoogleBooksClient(http)
        try:
            volumes = await client.by_isbn(isbn)
        except GoogleBooksUnavailable as exc:
            print(f"   FAILED: {exc}")
            return 1

    print(f"   volumes returned: {len(volumes)}")
    if not volumes:
        print("   -> Google Books has no volume for this ISBN")
        return 3

    wanted = isbn_variants(isbn)
    for i, vol in enumerate(volumes, start=1):
        print(f"\n3) Volume {i} — {vol.volume_id}")
        print(f"   title     : {vol.title}")
        print(f"   authors   : {vol.author_text or '(none)'}")
        print(f"   publisher : {vol.publisher or '(none)'}")
        print(f"   date      : {vol.published_date or '(none)'}")
        print(f"   ISBN-13   : {vol.isbn13 or '(none)'}")
        print(f"   ISBN-10   : {vol.isbn10 or '(none)'}")
        print(f"   language  : {vol.language or '(none)'}  pages: {vol.page_count or '?'}")
        images = vol.image_candidates()
        print(f"   cover URL : {images[0] if images else '(no image link)'}")
        if len(images) > 1 and images[1] != images[0]:
            print(f"   fallback  : {images[1]}")

        print(f"\n4) ISBN check — requested {isbn}, returned {vol.isbn13 or vol.isbn10 or '(none)'}")
        exact = bool(wanted & isbn_variants(vol.isbn13, vol.isbn10))
        print(f"   -> {'EXACT MATCH' if exact else 'DOES NOT MATCH — never used automatically'}")

        print("\n5) Cover image available")
        print(f"   -> {'yes' if images else 'no'}  (imageLinks keys: {sorted(vol.image_links) or 'none'})")

    print("\n6/7) Not downloaded, not uploaded, database untouched.")
    return 0


if __name__ == "__main__":
    isbn = clean_isbn(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_ISBN
    sys.exit(asyncio.run(main(isbn or DEFAULT_ISBN)))
