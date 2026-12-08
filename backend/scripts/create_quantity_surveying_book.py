"""Create the ONE authorised catalogue record: Quantity Surveying (Civil).

Authorised explicitly and only for this book. Nothing else is created,
modified or deleted.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.create_quantity_surveying_book           # dry run
    .venv\\Scripts\\python.exe -m scripts.create_quantity_surveying_book --apply   # real insert

Conventions copied from the project's own importers
(`scripts/import_missing_isbn_books.py` + `scripts/import_stock_books.py`):

* slug            = <title-slug>-<code lowercased>
* metadata.sku    = CODE (this is how every importer writes the stock CODE)
* author          = "N/A" when unknown (never invented)
* format          = "other" when the cover does not show the binding
* isbn / isbn13   = NULL — the cover carries no ISBN (45 such rows already exist)
* price_cents     = round(PKR * 100) — supplied by the client: PKR 1,000
* stock           = 5 — the catalogue's own established default
                    (`scripts/set_zero_stock_to_five.py` lifted every zero-stock
                    row to 5; no book is left at 0)

The cover is uploaded under the established object key
`{CODE}_{ISBN|noisbn}_client-image.jpg` and written with the project's own
`Store.update_cover()`, which can only touch the three cover columns.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
from PIL import Image, ImageOps  # noqa: E402

from app.services.cover_pipeline import (  # noqa: E402
    CoverHit,
    ensure_bucket,
    storage_object_exists,
    upload_cover_object,
)
from app.services.cover_import.store import Store  # noqa: E402
from app.services.cover_import.images import validate_cover  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
INCOMING = ROOT / "client-covers-incoming"
PHOTO = INCOMING / "WhatsApp Image 2026-12-08 at 8.47.34 PM (1).jpeg"
STATE = DOCS / ".quantity-surveying-create-state.json"

# --- the book, exactly as verified from the cover photo's OCR ---------------
TITLE = "QUANTITY SURVEYING (CIVIL232)"
AUTHOR = "ENGR. MUHAMMAD ASIF SHEIKH"
CODE = "L0001"                 # next unused letter (A-K in use) + 0001
PRICE_PKR = 1000               # client-supplied: "it is of 1000 pkr"
STOCK = 5                      # catalogue default (set_zero_stock_to_five)

# Top-level `subject`/`sub_subject` are TITLE CASE (verified against the live
# taxonomy: 142 rows read 'Engineering' / 'Civil Engineering'). `metadata`
# repeats them upper-case, which is how the stock importers store them.
SUBJECT = "Engineering"
SUB_SUBJECT = "Civil Engineering"
CATEGORY_ID = "1284a992-36ba-4a19-9e17-6f70463487fc"   # engineering--civil-engineering
COVER_SOURCE = "client-image"

# Re-encode rules, identical to `apply_client_image_covers.make_cover_bytes`.
MAX_EDGE = 1600
JPEG_QUALITY = 88


def slugify_title(title: str, code: str) -> str:
    """Same rule as `import_missing_isbn_books.slugify_title`."""
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:90] or "book"
    suffix = re.sub(r"[^a-z0-9]+", "-", (code or "").lower()).strip("-")
    return f"{base}-{suffix}" if suffix else base


def safe_key(code: str, isbn: str) -> str:
    """Same rule as `apply_client_image_covers.safe_key`."""
    code_part = "".join(c for c in (code or "book") if c.isalnum()) or "book"
    isbn_part = "".join(c for c in (isbn or "") if c.isalnum()) or "noisbn"
    return f"{code_part}_{isbn_part}_client-image"


def make_cover_bytes(path: Path) -> bytes:
    """EXIF-rotate, convert to RGB, cap the long edge, re-encode as JPEG.

    Nothing is cropped, stretched or retouched; the original is left on disk.
    """
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        width, height = img.size
        if max(width, height) > MAX_EDGE:
            scale = MAX_EDGE / max(width, height)
            img = img.resize((round(width * scale), round(height * scale)), Image.LANCZOS)
        buffer = io.BytesIO()
        img.save(buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    return buffer.getvalue()


def build_payload(cover_url: str | None, binding: str = "paperback") -> dict:
    """The row to insert. Only columns that exist on the live `books` table.

    `binding` comes from the photograph (a textbook in the client's photo is a
    paperback); `format` is only ever 'hardcover'/'paperback' in this catalogue.
    """
    return {
        "slug": slugify_title(TITLE, CODE),
        "title": TITLE,
        "author": AUTHOR,
        "description": None,
        "price_cents": PRICE_PKR * 100,
        "currency": "PKR",
        "cover_image_url": cover_url,
        "isbn": None,
        "isbn13": None,
        "category_id": CATEGORY_ID,
        "language": "en",
        "stock": STOCK,
        "format": binding,
        "publish_year": None,
        "subject": SUBJECT,
        "sub_subject": SUB_SUBJECT,
        "is_active": True,
        "discount_percent": 0,
        "metadata": {
            "sku": CODE,
            "pak_rs": PRICE_PKR,
            "source": "client-image-new-record",
            "subject": SUBJECT.upper(),
            "sub_subject": SUB_SUBJECT.upper(),
            "bind_raw": "PB",
            "audience": "2nd Year Civil and Architecture Technologies",
            "cover_photo": PHOTO.name,
        },
    }

async def preflight(store: Store) -> None:
    """Prove the record must be created, before anything is written."""
    print("-- preflight (read-only) -------------------------------------")

    if not PHOTO.exists():
        raise SystemExit(f"FAIL photograph not found: {PHOTO}")
    size = PHOTO.stat().st_size
    with Image.open(PHOTO) as probe:
        print(f"   photograph : {PHOTO.name} ({size:,} bytes, {probe.size[0]}x{probe.size[1]})")

    # 1) no duplicate by title, author or slug
    for label, params in (
        ("title  ~ QUANTITY SURVEYING", {"title": "ilike.*QUANTITY SURVEYING*"}),
        ("author ~ ASIF SHEIKH", {"author": "ilike.*ASIF*SHEIKH*"}),
        ("slug   ~ quantity-surveying", {"slug": "ilike.*quantity-surveying*"}),
    ):
        rows = await store.select("books", {"select": "id,title,author", **params, "limit": "5"})
        print(f"   {label:28s}: {len(rows)} row(s)")
        if rows:
            for r in rows:
                print(f"      {r['id']} | {r['title']} | {r['author']}")
            raise SystemExit("FAIL a matching record already exists — nothing created")

    # 2) the CODE must be free
    taken = await store.select(
        "books", {"select": "id,title", "metadata->>sku": f"eq.{CODE}", "limit": "5"}
    )
    print(f"   CODE {CODE} already in use  : {len(taken)} row(s)")
    if taken:
        raise SystemExit(f"FAIL CODE {CODE} is taken — nothing created")

    # 3) the slug must be free (it is UNIQUE in the schema)
    payload = build_payload(None)
    slug_taken = await store.select(
        "books", {"select": "id", "slug": f"eq.{payload['slug']}", "limit": "5"}
    )
    print(f"   slug already in use        : {len(slug_taken)} row(s)  ({payload['slug']})")
    if slug_taken:
        raise SystemExit("FAIL slug is taken — nothing created")

    print(f"   price_cents               : {payload['price_cents']} (PKR {PRICE_PKR:,})")
    print(f"   stock                     : {payload['stock']}")
    print("   preflight passed\n")


async def run(args: argparse.Namespace) -> int:
    async with httpx.AsyncClient(
        timeout=120, headers={"User-Agent": "AlliedBookCoCoverAudit/1.0"}
    ) as api:
        store = Store(api)
        await preflight(store)

        payload = build_payload(None)
        print("-- record to be inserted -------------------------------------")
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        print()

        if not args.apply:
            print("--apply not given: nothing was inserted or uploaded.")
            print(f"Object key would be: {safe_key(CODE, '')}.jpg")
            return 0

        # ---- 1) insert the record (cover set in a second, conditional step)
        print("-- inserting -------------------------------------------------")
        created = await store.insert("books", payload, returning=True)
        if not created:
            raise SystemExit("FAIL insert returned no row")
        book = created[0]
        book_id = book["id"]
        print(f"   id   : {book_id}")
        print(f"   slug : {book['slug']}")
        print(f"   sku  : {(book.get('metadata') or {}).get('sku')}")
        print(f"   price: {book['price_cents']}  stock: {book['stock']}")

        state = {"book_id": book_id, "code": CODE, "slug": book["slug"], "photo": PHOTO.name}
        STATE.write_text(json.dumps(state, indent=1), encoding="utf-8")

        # ---- 2) validate + re-encode the client photograph
        print("\n-- uploading cover -------------------------------------------")
        data = make_cover_bytes(PHOTO)
        validated = validate_cover(data, PHOTO.name)
        print(f"   re-encoded : {validated.bytes:,} bytes, "
              f"{validated.width}x{validated.height}, {validated.content_type}")

        key = safe_key(CODE, "")
        await ensure_bucket(api)
        url = await upload_cover_object(api, key, CoverHit(data, validated.content_type, COVER_SOURCE))
        if not url:
            raise SystemExit("FAIL upload returned no URL")
        if not await storage_object_exists(api, url):
            raise SystemExit("FAIL uploaded object could not be read back")
        print(f"   url        : {url}")

        # ---- 3) the three cover columns only, on this one row
        written = await store.update_cover(book_id, url=url, source=COVER_SOURCE)
        if not written:
            raise SystemExit("FAIL cover write failed")

        state.update({"cover_url": url, "cover_source": COVER_SOURCE})
        STATE.write_text(json.dumps(state, indent=1), encoding="utf-8")
        print(f"   cover_source set to '{COVER_SOURCE}'")
        return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="really insert, upload and write")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(run(args)))


if __name__ == "__main__":
    main()
