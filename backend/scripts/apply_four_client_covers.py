"""Apply the four client-provided covers from `client-covers-fix` in production.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.apply_four_client_covers            # dry run
    .venv\\Scripts\\python.exe -m scripts.apply_four_client_covers --apply    # upload + write
    .venv\\Scripts\\python.exe -m scripts.verify_four_client_covers           # verify

Exactly four books, each addressed by its verified production `books.id` and
guarded by its expected title / ISBN / SKU — there is no search, no bulk
matching and no insert. The pairing was made by looking at the artwork (title,
edition, author, publisher printed on the cover), not from the file names.

Every write follows the existing client-cover conventions
(`scripts/apply_client_image_covers.py`):

* the photo is EXIF-straightened, bounded to 1600 px and re-encoded as JPEG q92
  (the original file on disk is never modified);
* the bytes are validated with the project's own `validate_cover`;
* they are uploaded to the existing `book-covers` bucket as
  `{SKU}_{ISBN}_client-image.jpg` and read back (HTTP 200 + image type) before
  `books` is touched;
* only `cover_image_url`, `cover_source` (= `client-image`) and
  `cover_checked_at` are written, through
  `Store.update_cover_if_unchanged`, so a cover that changed meanwhile is
  refused instead of overwritten.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from PIL import Image, ImageOps

from app.services.cover_import.images import ImageRejected, validate_cover
from app.services.cover_import.store import Store
from app.services.cover_pipeline import (
    CoverHit,
    ensure_bucket,
    storage_object_exists,
    storage_object_url,
    upload_cover_object,
)

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "client-covers-fix"
STATE = ROOT / "docs" / ".client-covers-fix-apply-state.json"

COVER_SOURCE = "client-image"
MAX_EDGE = 1600
JPEG_QUALITY = 92

# Identified from the artwork in `client-covers-fix` (title / edition / author /
# publisher are printed on each cover). Each production row was then verified
# against its exact title, author, ISBN and stock CODE.
TARGETS: list[dict[str, Any]] = [
    {
        "n": 1,
        "file": "WhatsApp Image 2026-12-10 at 3.19.08 PM.jpeg",
        "book_id": "11f7339c-03a9-4060-b350-28896900eb6a",
        "title": "MARKETING OF AGRICULTURAL PRODUCTS 9TH ED.",
        "author": "KOHLS",
        "isbn": "9789332556966",
        "sku": "F5625",
        "cover_reads": "Marketing of Agricultural Products - Ninth Edition - "
                       "Richard L. Kohls, Joseph N. Uhl - PHI Eastern Economy Edition",
    },
    {
        "n": 2,
        "file": "WhatsApp Image 2026-12-10 at 3.14.58 PM.jpeg",
        "book_id": "d3ed93ed-84eb-4a0d-8ce2-9068f9faa772",
        "title": "CRYPTOGRAPHY AND NETWORK SECURITY PRINCIPLES AND PRACTICE 8THE ED.",
        "author": "STALLINGS",
        "isbn": "9789672864158",
        "sku": "J5331",
        "cover_reads": "Cryptography and Network Security - Principles and Practice - "
                       "Eighth Edition - William Stallings - Pearson Global Edition",
    },
    {
        "n": 3,
        "file": "WhatsApp Image 2026-12-10 at 3.13.57 PM.jpeg",
        "book_id": "27aeb645-7b5f-4812-b487-39dab14a144a",
        "title": "FUNDAMENTALS OF DATABASE SYSTEMS 7TH ED",
        "author": "ELMASRI",
        "isbn": "9789673498413",
        "sku": "I2907",
        "cover_reads": "Fundamentals of Database Systems - Seventh Edition - "
                       "Ramez Elmasri, Shamkant B. Navathe - Pearson",
    },
    {
        "n": 4,
        "file": "WhatsApp Image 2026-12-10 at 3.11.45 PM.jpeg",
        "book_id": "bfffbe9d-2c94-48e1-9ce9-8771b8f1c9e2",
        "title": "C HOW TO PROGRAM WITH CASE STUDIES INTRODUCING APPLICATIONS "
                 "PROGRAMMING AND SYSTEMS PROGRAMMING 9TH ED.",
        "author": "DEITEL",
        "isbn": "9789672864271",
        "sku": "K0195",
        "cover_reads": "C How to Program - Ninth Edition - Paul Deitel / Harvey Deitel - "
                       "with case studies introducing Applications Programming and "
                       "Systems Programming - Pearson Global Edition",
    },
]


def make_cover_bytes(path: Path) -> bytes:
    """EXIF-straighten, bound to 1600 px and re-encode as JPEG (Phase 4 rules)."""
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
    code_part = "".join(c for c in (code or "book") if c.isalnum()) or "book"
    isbn_part = "".join(c for c in (isbn or "") if c.isalnum()) or "noisbn"
    return f"{code_part}_{isbn_part}_client-image"


def guard(target: dict[str, Any], row: dict[str, Any]) -> list[str]:
    """The live row must still be the book that was verified before any write."""
    meta = row.get("metadata") or {}
    problems: list[str] = []
    if row.get("title") != target["title"]:
        problems.append(f"title is {row.get('title')!r}")
    if (row.get("isbn") or row.get("isbn13")) != target["isbn"]:
        problems.append(f"isbn is {row.get('isbn')!r}/{row.get('isbn13')!r}")
    if str(meta.get("sku") or "") != target["sku"]:
        problems.append(f"sku is {meta.get('sku')!r}")
    if (row.get("author") or "") != target["author"]:
        problems.append(f"author is {row.get('author')!r}")
    return problems


async def apply_one(
    store: Store, api: httpx.AsyncClient, target: dict[str, Any], *, dry: bool
) -> dict[str, Any]:
    """Validate -> re-encode -> upload -> read back -> conditional write."""
    path = SOURCE / target["file"]
    if not path.exists():
        return {"n": target["n"], "result": "failed", "reason": "source image missing"}

    row = await store.get_live_cover(target["book_id"])
    if not row:
        return {"n": target["n"], "result": "failed", "reason": "book id not in production"}
    problems = guard(target, row)
    if problems:
        return {
            "n": target["n"],
            "book_id": target["book_id"],
            "title": target["title"],
            "result": "refused",
            "reason": "record changed: " + "; ".join(problems),
        }

    previous_url = row.get("cover_image_url")
    previous_source = row.get("cover_source")

    try:
        data = make_cover_bytes(path)
        validated = validate_cover(data, target["file"])
    except ImageRejected as exc:
        return {"n": target["n"], "result": "failed", "reason": f"image rejected: {exc}"}
    except Exception as exc:  # noqa: BLE001
        return {
            "n": target["n"],
            "result": "failed",
            "reason": f"could not read image: {type(exc).__name__}",
        }

    key = safe_key(target["sku"], target["isbn"])
    expected_url = storage_object_url(key, validated.content_type)
    result: dict[str, Any] = {
        "n": target["n"],
        "file": target["file"],
        "book_id": target["book_id"],
        "title": row.get("title"),
        "author": row.get("author"),
        "sku": target["sku"],
        "isbn": target["isbn"],
        "cover_reads": target.get("cover_reads"),
        "previous_cover_url": previous_url,
        "previous_cover_source": previous_source,
        "object_key": key,
        "cover_url": expected_url,
        "cover_source": COVER_SOURCE,
        "width": validated.width,
        "height": validated.height,
        "bytes": validated.bytes,
    }

    if dry:
        result["result"] = "dry-run"
        return result

    await ensure_bucket(api)
    url = await upload_cover_object(
        api, key, CoverHit(data, validated.content_type, COVER_SOURCE)
    )
    if not url or url != expected_url:
        return {**result, "result": "failed", "reason": f"upload failed (url={url})"}
    if not await storage_object_exists(api, url):
        return {
            **result,
            "result": "failed",
            "reason": "uploaded object could not be read back",
        }

    written = await store.update_cover_if_unchanged(
        target["book_id"],
        url=url,
        source=COVER_SOURCE,
        expected_cover_url=previous_url,
    )
    if not written:
        return {**result, "result": "skipped", "reason": "cover changed at write time"}

    check = await store.get_live_cover(target["book_id"]) or {}
    if check.get("cover_image_url") != url:
        return {**result, "result": "failed", "reason": "the write did not stick"}
    if check.get("cover_source") != COVER_SOURCE:
        return {**result, "result": "failed", "reason": "cover_source did not stick"}
    result["result"] = "applied"
    return result


async def main(args: argparse.Namespace) -> int:
    state: dict[str, Any] = {}
    if STATE.exists():
        try:
            state = json.loads(STATE.read_text(encoding="utf-8"))
        except ValueError:
            state = {}
    headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}
    async with httpx.AsyncClient(timeout=90, headers=headers) as api:
        store = Store(api)
        for target in TARGETS:
            try:
                outcome = await apply_one(store, api, target, dry=not args.apply)
            except Exception as exc:  # noqa: BLE001
                outcome = {
                    "n": target["n"],
                    "book_id": target["book_id"],
                    "title": target["title"],
                    "result": "failed",
                    "reason": f"{type(exc).__name__}: {exc}",
                }
            state[str(target["n"])] = outcome
            print(
                f"[{target['n']}] {outcome['result']:8s} "
                f"{str(outcome.get('title'))[:56]:56s} {str(outcome.get('reason') or '')[:60]}",
                flush=True,
            )
            if args.apply:
                STATE.write_text(
                    json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8"
                )
    if not args.apply:
        print("\n--apply not given: nothing was uploaded or written.")
    else:
        print(f"\nstate: {STATE}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    raise SystemExit(asyncio.run(main(parser.parse_args())))
