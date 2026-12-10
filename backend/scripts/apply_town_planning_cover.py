"""Replace the cover of ONE book: Evolution of Town Planning in Pakistan (G6612).

Authorised explicitly for this one record. Follows the project's existing
client-image convention exactly (`scripts/apply_client_image_covers.py`):

* the photo is EXIF-rotated, converted to RGB and re-encoded as JPEG with the
  long edge capped at 1600 px (nothing cropped, stretched or retouched);
* it is validated with the project's own `validate_cover` before upload;
* it is uploaded to the existing `book-covers` bucket under
  `{CODE}_{ISBN}_client-image.jpg`;
* the object is read back (HTTP 200 + image type) before `books` changes;
* only `cover_image_url`, `cover_source`, `cover_checked_at` are written, via
  `Store.update_cover_if_unchanged`, so a cover that changed meanwhile is refused.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.apply_town_planning_cover           # dry run
    .venv\\Scripts\\python.exe -m scripts.apply_town_planning_cover --apply   # write
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
from PIL import Image, ImageOps  # noqa: E402

from app.services.cover_import.images import ImageRejected, validate_cover  # noqa: E402
from app.services.cover_import.store import Store  # noqa: E402
from app.services.cover_pipeline import (  # noqa: E402
    CoverHit,
    ensure_bucket,
    storage_object_exists,
    upload_cover_object,
)

ROOT = Path(__file__).resolve().parents[2]
PHOTO = (
    ROOT / "client-covers-incoming" / "WhatsApp Image 2026-12-10 at 3.19.08 PM.jpeg"
)
STATE = ROOT / "docs" / ".town-planning-cover-state.json"

BOOK_ID = "a08452ae-dde4-4025-9103-6dbae9e5f1f9"
CODE = "G6612"
ISBN = "9789695470213"
TITLE = (
    "EVOLUTION OF TOWN PLANNING IN PAKISTAN WITH A SPECIFIC REFERENCE "
    "TO PUNJAB PROVINCE"
)

COVER_SOURCE = "client-image"
MAX_EDGE = 1600
JPEG_QUALITY = 92


def make_cover_bytes(path: Path) -> bytes:
    """Same transform as `apply_client_image_covers.make_cover_bytes`."""
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        width, height = img.size
        if max(width, height) > MAX_EDGE:
            scale = MAX_EDGE / max(width, height)
            img = img.resize((round(width * scale), round(height * scale)), Image.LANCZOS)
        buffer = io.BytesIO()
        img.save(buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    return buffer.getvalue()


def safe_key(code: str, isbn: str) -> str:
    """Same rule as `apply_client_image_covers.safe_key`."""
    code_part = "".join(c for c in (code or "book") if c.isalnum()) or "book"
    isbn_part = "".join(c for c in (isbn or "") if c.isalnum()) or "noisbn"
    return f"{code_part}_{isbn_part}_client-image"



async def run(args: argparse.Namespace) -> int:
    async with httpx.AsyncClient(
        timeout=120, headers={"User-Agent": "AlliedBookCoCoverAudit/1.0"}
    ) as api:
        store = Store(api)

        print("-- current row (read-only) ----------------------------------")
        live = await store.get_live_cover(BOOK_ID)
        if not live:
            raise SystemExit(f"FAIL book {BOOK_ID} not found")
        meta = live.get("metadata") or {}
        print(f"   id           : {live['id']}")
        print(f"   title        : {live['title']}")
        print(f"   CODE (sku)   : {meta.get('sku')}")
        print(f"   isbn         : {live.get('isbn')}")
        print(f"   cover_source : {live.get('cover_source')}")
        print(f"   cover_url    : {live.get('cover_image_url')}")

        # Guard: this is the one authorised record, identified by CODE + ISBN.
        if meta.get("sku") != CODE:
            raise SystemExit(f"FAIL expected CODE {CODE} on this row — nothing changed")
        if live.get("isbn") != ISBN:
            raise SystemExit(f"FAIL expected ISBN {ISBN} on this row — nothing changed")

        previous_url = live.get("cover_image_url")

        print("\n-- source photo ---------------------------------------------")
        print(f"   file         : {PHOTO.name}")
        if not PHOTO.exists():
            raise SystemExit(f"FAIL photo not found: {PHOTO}")

        data = make_cover_bytes(PHOTO)
        try:
            validated = validate_cover(data, PHOTO.name)
        except ImageRejected as exc:
            raise SystemExit(f"FAIL photo rejected: {exc}") from exc
        print(f"   re-encoded   : {validated.bytes:,} bytes, "
              f"{validated.width}x{validated.height}, {validated.content_type}")

        key = safe_key(CODE, ISBN)
        print(f"   object key   : {key}.jpg")
        if not args.apply:
            print("\n--apply not given: nothing was uploaded or written.")
            return 0

        print("\n-- uploading ------------------------------------------------")
        await ensure_bucket(api)
        url = await upload_cover_object(
            api, key, CoverHit(data, validated.content_type, COVER_SOURCE)
        )
        if not url:
            raise SystemExit("FAIL upload returned no URL")
        print(f"   url          : {url}")

        if not await storage_object_exists(api, url):
            raise SystemExit("FAIL uploaded object could not be read back")
        res = await api.get(url)
        print(f"   read back    : HTTP {res.status_code}, "
              f"{res.headers.get('content-type')}, {len(res.content):,} bytes")

        print("\n-- writing the three cover columns --------------------------")
        ok = await store.update_cover_if_unchanged(
            BOOK_ID, url=url, source=COVER_SOURCE, expected_cover_url=previous_url
        )
        if not ok:
            raise SystemExit(
                "FAIL conditional write refused (the cover changed meanwhile) "
                f"— uploaded {url} but the row was not updated"
            )

        after = await store.get_live_cover(BOOK_ID)
        print(f"   cover_source : {after.get('cover_source')}")
        print(f"   cover_url    : {after.get('cover_image_url')}")

        if after.get("cover_image_url") != url:
            raise SystemExit("FAIL database does not hold the new URL")
        if after.get("cover_source") != COVER_SOURCE:
            raise SystemExit(f"FAIL cover_source is {after.get('cover_source')!r}")

        STATE.write_text(
            json.dumps(
                {
                    "book_id": BOOK_ID,
                    "code": CODE,
                    "isbn": ISBN,
                    "title": TITLE,
                    "previous_cover_url": previous_url,
                    "new_cover_url": url,
                    "cover_source": COVER_SOURCE,
                },
                indent=1,
            ),
            encoding="utf-8",
        )
        print(f"\nstate written: {STATE}")
        print("COVER UPDATED.")
        return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="really upload and write")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(run(args)))


if __name__ == "__main__":
    main()
