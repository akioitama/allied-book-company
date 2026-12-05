"""Apply one admin-supplied cover photo (the same path as the admin route).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.set_cover_photo <CODE> <ISBN> "<image path>" [--apply]

Uses `app.services.cover_import.manual.apply_manual_cover`, so the upload gets
exactly the admin dashboard's guarantees:

  * the stock CODE must exist and the ISBN must belong to that record;
  * the image is validated (format / minimum size / cover-like shape / not blank);
  * it is stored as `{CODE}_{ISBN}_manual.jpg` so it never overwrites a source cover;
  * the stored file is read back before `books` is touched;
  * only the three cover columns are written, and only if the cover did not
    change underneath us.

Without `--apply` nothing is uploaded and nothing is written.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.services.cover_import.manual import (  # noqa: E402
    ManualCoverError,
    apply_manual_cover,
)
from app.services.cover_import.store import Store, StoreError  # noqa: E402


async def main(argv: list[str]) -> int:
    apply = "--apply" in argv
    args = [a for a in argv if not a.startswith("--")]
    if len(args) < 3:
        print(__doc__)
        return 2
    code, isbn, image_path = args[0], args[1], args[2]

    path = Path(image_path)
    if not path.exists():
        print(f"image not found: {path}")
        return 2
    data = path.read_bytes()
    print(f"image          : {path.name} ({len(data) // 1024} KB)")

    async with httpx.AsyncClient(timeout=60) as client:
        store = Store(client)
        book, matched_by, note = await store.find_book(code.upper(), isbn)
        if not book:
            print(f"REFUSED: {note or 'no book for that CODE'}")
            return 2
        print(f"matched        : {book['title']}  [{matched_by}]")
        print(f"current cover  : {book.get('cover_image_url')}")

        if not apply:
            print("\n--apply not given: nothing uploaded, nothing written.")
            return 0

        try:
            result = await apply_manual_cover(
                store,
                code=code,
                isbn=isbn,
                data=data,
                filename=path.name,
                note="admin-supplied photo",
                actor="admin",
            )
        except ManualCoverError as exc:
            print(f"REFUSED: {exc}")
            return 1
        except StoreError as exc:
            print(f"STORE ERROR: {exc}")
            return 1

        print("\nAPPLIED")
        print(f"  cover_image_url : {result['cover_image_url']}")
        print(f"  cover_source    : {result['cover_source']}")
        print(f"  size            : {result['width']}x{result['height']}")
        print(f"  previous        : {result['previous_cover_url']}")

        check = await client.get(result["cover_image_url"])
        print(f"  read-back       : HTTP {check.status_code}, "
              f"{check.headers.get('content-type')}, {len(check.content) // 1024} KB")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
