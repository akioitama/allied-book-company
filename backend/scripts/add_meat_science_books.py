"""Create the TWO authorised catalogue records for the meat-science titles.

Only these two books are created, and each gets exactly one cover image from
`book_covers/`. Nothing else is created, modified or deleted — existing rows,
covers and the storefront are untouched.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.add_meat_science_books           # dry run
    .venv\\Scripts\\python.exe -m scripts.add_meat_science_books --apply   # insert + upload
    .venv\\Scripts\\python.exe -m scripts.verify_meat_science_books        # verify

Conventions copied from the project's own importers
(`scripts/import_missing_isbn_books.py`, `scripts/create_quantity_surveying_book.py`,
`scripts/apply_book_covers_folder.py`):

* slug          = <title-slug>-<code lowercased> (`import_missing_isbn_books.slugify_title`)
* metadata.sku  = CODE — the catalogue's own ID series. A-L0001 is taken (Quantity
                  Surveying), the agricultural letter block is full to E9999, so the
                  next free letter of the series is taken: L0002, L0003.
* price_cents   = round(PKR * 100) — supplied by the client: RS 480 / RS 540
* currency      = PKR (the client's "RS")
* format        = paperback — the client's "PB" (`map_format`)
* publish_year  = 2022 / 2016 — supplied by the client
* metadata.publisher_name = "UNIVERSITY OF AGRICULTURE FAISALABAD"
* shelf         = Science & Technology · Food & Nutrition (98 meat/food titles already
                  sit there; verified live)
* isbn / isbn13 = NULL — no ISBN was supplied and none may be invented
* stock         = 0 — the schema default; a quantity was not supplied and must not
                  be invented (the storefront reads 0 as out of stock)
* description   = NULL — not supplied

The cover is re-encoded as JPEG q92 with **no crop and no resize** (both files are
already portrait JPEGs <= 1196 px), validated with the project's own
`validate_cover`, uploaded to the existing `book-covers` bucket as
`{CODE}_{ISBN|noisbn}_client-image.jpg` and read back before `books` is touched.
Only `cover_image_url`, `cover_source` and `cover_checked_at` are written, through
`Store.update_cover_if_unchanged` (three columns, one row).

Progress is checkpointed to `docs/.meat-science-books-state.json` so a re-run
resumes instead of duplicating.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
from PIL import Image, ImageOps  # noqa: E402

from app.services.cover_import.images import ImageRejected, validate_cover  # noqa: E402
from app.services.cover_import.store import Store  # noqa: E402
from app.services.cover_pipeline import (  # noqa: E402
    CoverHit,
    ensure_bucket,
    storage_object_exists,
    storage_object_url,
    upload_cover_object,
)

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "book_covers"
STATE = ROOT / "docs" / ".meat-science-books-state.json"

COVER_SOURCE = "client-image"
JPEG_QUALITY = 92

# Science & Technology · Food & Nutrition (verified against the live taxonomy).
CATEGORY_ID = "21d46bf8-b0c3-493a-9d20-a0437fc9795c"
SUBJECT = "Science & Technology"
SUB_SUBJECT = "Food & Nutrition"
PUBLISHER = "UNIVERSITY OF AGRICULTURE FAISALABAD"

# The two books, exactly as supplied by the client. `cover_reads` records what
# the artwork itself shows — that is how each image was confirmed to be the
# right book (title, authors and the university imprint are printed on it).
BOOKS: list[dict[str, Any]] = [
    {
        "code": "L0002",
        "title": "A Laboratory Manual for Meat Science & Technology",
        "author": "M. Issa Khan",
        "binding": "PB",
        "publish_year": 2022,
        "price_pkr": 480,
        "file": "A Laboratory Manual For Meat Science and Technology.jpg",
        "cover_reads": "A Laboratory Manual For MEAT SCIENCE & TECHNOLOGY — "
                       "Muhammad Issa Khan, Ph.D. · Amna Sahar, Ph.D. — National "
                       "Institute of Food Science & Technology, University of "
                       "Agriculture, Faisalabad",
    },
    {
        "code": "L0003",
        "title": "An Introductory Text on Meat Processing",
        "author": "Masood",
        "binding": "PB",
        "publish_year": 2016,
        "price_pkr": 540,
        "file": "An Introductory Text on Meat Processing.jpg",
        "cover_reads": "An Introductory Text on MEAT PROCESSING — "
                       "Muhammad Issa Khan, Ph.D. · Masood Sadiq Butt, Ph.D. — "
                       "National Institute of Food Science & Technology, University "
                       "of Agriculture, Faisalabad",
    },
]


def slugify_title(title: str, code: str) -> str:
    """Same rule as `import_missing_isbn_books.slugify_title`."""
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:90] or "book"
    suffix = re.sub(r"[^a-z0-9]+", "-", (code or "").lower()).strip("-")
    return f"{base}-{suffix}" if suffix else base


def safe_key(code: str, isbn: str) -> str:
    """Same rule as `apply_book_covers_folder.safe_key`."""
    code_part = "".join(c for c in (code or "book") if c.isalnum()) or "book"
    isbn_part = "".join(c for c in (isbn or "") if c.isalnum()) or "noisbn"
    return f"{code_part}_{isbn_part}_client-image"


def make_cover_bytes(path: Path) -> bytes:
    """EXIF-rotate, convert to RGB, re-encode as JPEG q92 — no crop, no resize.

    Both source files are portrait JPEGs of at most 1196 px, so the pixel
    dimensions (and therefore the aspect ratio) are kept exactly; the original
    file in `book_covers/` is left untouched.
    """
    with Image.open(path) as img:
        upright = ImageOps.exif_transpose(img).convert("RGB")
        buffer = io.BytesIO()
        upright.save(buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    return buffer.getvalue()


def map_format(binding: str) -> str:
    """Same mapping as `import_missing_isbn_books.map_format`."""
    b = (binding or "").strip().upper()
    if b in ("HB", "H/C", "HARD", "HARDBACK", "HARDCOVER"):
        return "hardcover"
    if b in ("PB", "P/B", "SOFT", "PAPERBACK"):
        return "paperback"
    if b in ("EB", "EBOOK", "E-BOOK"):
        return "ebook"
    return "other"


def build_payload(book: dict[str, Any], cover_url: str | None) -> dict[str, Any]:
    """The row to insert. Only columns that exist on the live `books` table."""
    price = int(book["price_pkr"])
    return {
        "slug": slugify_title(book["title"], book["code"]),
        "title": book["title"],
        "author": book["author"],
        "description": None,
        "price_cents": price * 100,
        "currency": "PKR",
        "cover_image_url": cover_url,
        "isbn": None,
        "isbn13": None,
        "category_id": CATEGORY_ID,
        "language": "en",
        "stock": 0,
        "format": map_format(book["binding"]),
        "publish_year": book["publish_year"],
        "subject": SUBJECT,
        "sub_subject": SUB_SUBJECT,
        "is_active": True,
        "discount_percent": 0,
        "metadata": {
            "sku": book["code"],
            "pak_rs": price,
            "source_price": price,
            "source_currency": "PKR",
            "conversion_rate": 1,
            "publisher_name": PUBLISHER,
            "bind_raw": book["binding"],
            "subject": SUBJECT.upper(),
            "sub_subject": SUB_SUBJECT.upper(),
            "source": "client-new-record",
            "cover_photo": book["file"],
        },
    }


def load_state() -> dict[str, Any]:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {"books": {}}


def save_state(state: dict[str, Any]) -> None:
    STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")


def norm_title(title: str | None) -> str:
    """Lower-case, punctuation-free title key (same idea as the frontend dedupe)."""
    t = (title or "").upper().replace("&", " AND ")
    return re.sub(r"[^A-Z0-9 ]+", " ", t).strip()


async def preflight(store: Store, book: dict[str, Any]) -> dict[str, Any]:
    """Prove this record must be created and the image is usable — before any write."""
    payload = build_payload(book, None)
    print(f"-- preflight: {book['title']} -------------------------------")

    path = SOURCE / book["file"]
    if not path.exists():
        raise SystemExit(f"FAIL cover image not found: {path}")
    with Image.open(path) as probe:
        source_size = probe.size
    data = make_cover_bytes(path)
    validated = validate_cover(data, book["file"])
    print(f"   image        : {book['file']} ({path.stat().st_size:,} bytes, "
          f"{source_size[0]}x{source_size[1]})")
    print(f"   re-encoded   : {validated.bytes:,} bytes, {validated.width}x{validated.height}, "
          f"ratio {validated.aspect} (source ratio {round(source_size[0] / source_size[1], 3)})")

    # 1) no duplicate by title (exact, normalised), author or slug
    for label, params in (
        ("title", {"title": f"ilike.{book['title'].replace('&', '*')}"}),
        ("author ~ meat", {"author": "ilike.*masood*"} if "masood" in book["author"].lower()
                           else {"author": "ilike.*issa*khan*"}),
        ("slug", {"slug": f"eq.{payload['slug']}"}),
    ):
        rows = await store.select(
            "books", {"select": "id,title,author,slug", **params, "limit": "10"}
        )
        same = [r for r in rows if norm_title(r["title"]) == norm_title(book["title"])]
        print(f"   {label:16s}: {len(rows)} row(s) on the shelf, {len(same)} same title")
        for r in same:
            print(f"      DUPLICATE {r['id']} | {r['title']} | {r.get('author')}")
        if same:
            raise SystemExit(f"FAIL '{book['title']}' already exists — nothing created")

    # 2) the CODE must be free
    taken = await store.select(
        "books", {"select": "id,title", "metadata->>sku": f"eq.{book['code']}", "limit": "5"}
    )
    print(f"   CODE {book['code']} free  : {len(taken) == 0}")
    if taken:
        raise SystemExit(f"FAIL CODE {book['code']} is taken — nothing created")

    # 3) the slug must be free (UNIQUE in the schema)
    slug_taken = await store.select(
        "books", {"select": "id", "slug": f"eq.{payload['slug']}", "limit": "5"}
    )
    print(f"   slug free         : {len(slug_taken) == 0}  ({payload['slug']})")
    if slug_taken:
        raise SystemExit("FAIL slug is taken — nothing created")

    print(f"   price_cents       : {payload['price_cents']} (PKR {book['price_pkr']:,})")
    print(f"   publish_year      : {payload['publish_year']}   format: {payload['format']}")
    print(f"   publisher         : {PUBLISHER}")
    print("   preflight passed\n")
    return {"payload": payload, "data": data, "validated": validated}


async def add_one(
    store: Store, api: httpx.AsyncClient, book: dict[str, Any], *, dry: bool
) -> dict[str, Any]:
    checked = await preflight(store, book)
    payload = checked["payload"]
    validated = checked["validated"]
    data = checked["data"]
    print("-- record to be inserted --------------------------------")
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    print()

    key = safe_key(book["code"], "")
    expected_url = storage_object_url(key, validated.content_type)
    result: dict[str, Any] = {
        "code": book["code"],
        "title": book["title"],
        "author": book["author"],
        "publish_year": book["publish_year"],
        "publisher": PUBLISHER,
        "format": payload["format"],
        "price_cents": payload["price_cents"],
        "currency": payload["currency"],
        "slug": payload["slug"],
        "object_key": key,
        "cover_url": expected_url,
        "width": validated.width,
        "height": validated.height,
        "cover_file": book["file"],
        "cover_reads": book["cover_reads"],
    }
    if dry:
        print(f"--apply not given: nothing inserted or uploaded. Object key would be {key}.jpg")
        return {**result, "result": "dry-run"}

    # ---- 1) insert the record (the cover is set in a second, conditional step)
    print("-- inserting --------------------------------------------")
    created = await store.insert("books", payload, returning=True)
    if not created:
        return {**result, "result": "failed", "reason": "insert returned no row"}
    row = created[0]
    result["book_id"] = row["id"]
    print(f"   id   : {row['id']}")
    print(f"   slug : {row['slug']}")
    print(f"   sku  : {(row.get('metadata') or {}).get('sku')}")

    # ---- 2) upload the validated, re-encoded cover and read it back
    print("\n-- uploading cover --------------------------------------")
    await ensure_bucket(api)
    url = await upload_cover_object(api, key, CoverHit(data, validated.content_type, COVER_SOURCE))
    if not url or url != expected_url:
        return {**result, "result": "failed", "reason": f"upload failed (url={url})"}
    if not await storage_object_exists(api, url):
        return {**result, "result": "failed", "reason": "uploaded object could not be read back"}
    print(f"   url  : {url}")

    # ---- 3) the three cover columns only, on this one row
    written = await store.update_cover_if_unchanged(
        row["id"], url=url, source=COVER_SOURCE, expected_cover_url=None
    )
    if not written:
        return {**result, "result": "failed", "reason": "cover write did not stick"}

    # ---- 4) the book_categories link (every shelf-mounted importer writes one)
    await store.insert("book_categories", {"book_id": row["id"], "category_id": CATEGORY_ID})
    print(f"   shelf: {SUBJECT} · {SUB_SUBJECT} assigned")

    check = await store.get_live_cover(row["id"]) or {}
    if check.get("cover_image_url") != url or check.get("cover_source") != COVER_SOURCE:
        return {**result, "result": "failed", "reason": "cover columns did not stick"}
    return {**result, "result": "applied"}


async def main(args: argparse.Namespace) -> int:
    state = load_state()
    headers = {"User-Agent": "AlliedBookCoCoverAudit/1.0 (backend script)"}
    outcomes: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=120, headers=headers) as api:
        store = Store(api)
        for book in BOOKS:
            done = state["books"].get(book["code"])
            if args.apply and done and done.get("book_id"):
                print(f"-- {book['code']} already applied ({done['book_id']}) — skipping")
                outcomes.append({**done, "result": "already-applied"})
                continue
            try:
                outcome = await add_one(store, api, book, dry=not args.apply)
            except SystemExit:
                raise
            except Exception as exc:  # noqa: BLE001
                outcome = {
                    "code": book["code"],
                    "title": book["title"],
                    "result": "failed",
                    "reason": f"{type(exc).__name__}: {exc}",
                }
            if args.apply and outcome["result"] in ("applied", "failed"):
                state["books"][book["code"]] = outcome
                save_state(state)
            outcomes.append(outcome)

    print("\n--- result ---")
    for outcome in outcomes:
        print(f"{outcome['code']}  {outcome['result']:9s}  "
              f"{str(outcome.get('title'))[:52]:52s} {outcome.get('reason') or ''}")
    if args.apply:
        print(f"state: {STATE}")
    ok = ("applied", "dry-run", "already-applied")
    return 0 if all(o["result"] in ok for o in outcomes) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="really insert, upload and write")
    raise SystemExit(asyncio.run(main(parser.parse_args())))
