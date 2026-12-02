"""Verify the manual cover upload end-to-end, including its refusals.

    python -m scripts.test_manual_cover [--apply]

Downloads a public-domain cover from Open Library (no Amazon access involved),
converts it to a temporary JPEG, and calls the same code path the admin route
uses. Without `--apply` every step runs except the final database write, so the
result is reported without changing the shop.

Refusals checked (these must never write):
  * unknown stock CODE
  * ISBN that does not belong to that CODE
  * a non-image file
"""

from __future__ import annotations

import asyncio
import io
import sys
from pathlib import Path

import httpx
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.services.cover_import.manual import ManualCoverError, apply_manual_cover  # noqa: E402
from app.services.cover_import.store import Store  # noqa: E402

CODE = "F1917"          # WETLANDS 6TH ED — a real inventory row
ISBN = "9781119826934"
WRONG_ISBN = "9781435480742"
SOURCE = "https://covers.openlibrary.org/b/id/9781127-L.jpg?default=false"


async def main(apply: bool) -> int:
    async with httpx.AsyncClient(timeout=40) as client:
        store = Store(client)
        book = await store.get_book_by_code(CODE)
        if not book:
            print(f"CODE {CODE} not found — pick another test row")
            return 2
        print("book:", book["title"], "| current cover:", (book.get("cover_image_url") or "")[-40:])

        res = await client.get(SOURCE, follow_redirects=True)
        res.raise_for_status()
        with Image.open(io.BytesIO(res.content)) as img:
            buf = io.BytesIO()
            img.convert("RGB").save(buf, format="JPEG", quality=90)
        jpeg = buf.getvalue()
        print("test image:", f"{img.width}x{img.height}", f"{len(jpeg) // 1024} KB")

        # 1. Unknown CODE must be refused
        try:
            await apply_manual_cover(store, code="ZZZZ9", isbn=ISBN, data=jpeg)
            print("FAIL: unknown CODE was accepted")
        except ManualCoverError as exc:
            print("refused unknown CODE ->", exc)

        # 2. ISBN that belongs to a different book must be refused
        try:
            await apply_manual_cover(store, code=CODE, isbn=WRONG_ISBN, data=jpeg)
            print("FAIL: mismatched ISBN was accepted")
        except ManualCoverError as exc:
            print("refused mismatched ISBN ->", exc)

        # 3. Not an image must be refused
        try:
            await apply_manual_cover(store, code=CODE, isbn=ISBN, data=b"not an image")
            print("FAIL: non-image was accepted")
        except ManualCoverError as exc:
            print("refused non-image ->", exc)

        if not apply:
            print("\n--apply not given: no upload and no database write were performed.")
            return 0

        # 4. The real upload + guarded update
        result = await apply_manual_cover(
            store, code=CODE, isbn=ISBN, data=jpeg, filename="test.jpg", note="integration test"
        )
        print("applied ->", result["cover_image_url"])
        check = await client.get(result["cover_image_url"])
        print("stored image:", check.status_code, check.headers.get("content-type"), len(check.content))
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main("--apply" in sys.argv)))
