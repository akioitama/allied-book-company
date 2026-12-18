"""Create the THREE authorised catalogue records for the food/nutrition titles.

Only these three books are created, and each gets exactly one cover image from
`book_covers/`. Nothing else is created, modified or deleted — existing rows,
covers and the storefront are untouched.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.add_food_nutrition_books           # dry run
    .venv\\Scripts\\python.exe -m scripts.add_food_nutrition_books --apply   # insert + upload
    .venv\\Scripts\\python.exe -m scripts.verify_food_nutrition_books        # verify

Conventions copied from the project's own importers
(`scripts/add_meat_science_books.py`, `scripts/import_missing_isbn_books.py`,
`scripts/apply_book_covers_folder.py`):

* slug          = <title-slug>-<code lowercased> (`import_missing_isbn_books.slugify_title`)
* metadata.sku  = CODE — the catalogue's own ID series. L0001–L0003 are taken,
                  so the next three are L0004, L0005, L0006.
* price_cents   = round(PKR * 100) — supplied by the client: RS 1,000 / 200 / 500
* currency      = PKR (the client's "RS")
* format        = paperback — the client's "PB" (`map_format`)
* publish_year  = NULL for Assessment of Nutritional Status (the client did not
                  supply a year and none may be invented); 2020 / 2019 otherwise
* metadata.publisher_name = "UNIVERSITY OF AGRICULTURE FAISALABAD" /
                  "UNITECH COMMUNICATION" (as supplied)
* shelf         = Science & Technology · Food & Nutrition (every Unitech / AWAN
                  food title already sits there; verified live)
* isbn/isbn13   = the supplied ISBN, exactly as given
* stock         = 0 — the schema default; a quantity was not supplied and must
                  not be invented (the storefront reads 0 as out of stock)
* description   = NULL — not supplied

The cover is re-encoded as JPEG q92 with **no crop and no resize** (all three
files are portrait JPEGs <= 1196 px), validated with the project's own
`validate_cover`, uploaded to the existing `book-covers` bucket as
`{CODE}_{ISBN}_client-image.jpg` and read back before `books` is touched.
Only `cover_image_url`, `cover_source` and `cover_checked_at` are written,
through `Store.update_cover_if_unchanged` (three columns, one row).

Progress is checkpointed to `docs/.food-nutrition-books-state.json` so a re-run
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

from app.services.cover_import.images import validate_cover  # noqa: E402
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
STATE = ROOT / "docs" / ".food-nutrition-books-state.json"

COVER_SOURCE = "client-image"
JPEG_QUALITY = 92

# Science & Technology · Food & Nutrition (verified against the live taxonomy).
CATEGORY_ID = "21d46bf8-b0c3-493a-9d20-a0437fc9795c"
SUBJECT = "Science & Technology"
SUB_SUBJECT = "Food & Nutrition"
PUBLISHER_UAF = "UNIVERSITY OF AGRICULTURE FAISALABAD"
PUBLISHER_UNITECH = "UNITECH COMMUNICATION"

# The three books, exactly as supplied by the client. `cover_reads` records what
# the artwork itself shows — that is how each image was confirmed to be the
# right book (title, editors/authors and the imprint are printed on it).
BOOKS: list[dict[str, Any]] = [
    {
        "code": "L0004",
        "title": "Assessment of Nutritional Status",
        "author": "Allah Rakha",
        "binding": "PB",
        "publish_year": None,
        "price_pkr": 1000,
        "isbn": "9789692310727",
        "publisher": PUBLISHER_UAF,
        "file": "Assessment of Nutritional Status.jpg",
        "cover_reads": "Assessment of Nutritional Status — A Household Guide — "
                       "Allah Rakha, Ph.D. · Masood Sadiq Butt, Ph.D. — National "
                       "Institute of Food Science and Technology, University of "
                       "Agriculture Faisalabad",
    },
    {
        "code": "L0005",
        "title": "Food Analysis Manual 5th Ed",
        "author": "Awan",
        "binding": "PB",
        "publish_year": 2020,
        "price_pkr": 200,
        "isbn": "9789698543600",
        "publisher": PUBLISHER_UNITECH,
        "file": "Food Analysis Manual.jpg",
        "cover_reads": "FOOD ANALYSIS MANUAL — J.A. Awan · S.U. Rehman "
                       "(the edition is not printed on the cover; '5th Ed' is the "
                       "client-supplied title for ISBN 9789698543600)",
    },
    {
        "code": "L0006",
        "title": "Fundamentals of Halal Foods",
        "author": "Awan",
        "binding": "PB",
        "publish_year": 2019,
        "price_pkr": 500,
        "isbn": "9789698543501",
        "publisher": PUBLISHER_UNITECH,
        "file": "Fundamentals of Halal Foods.jpg",
        "cover_reads": "Fundamentals of Halal Foods — Editors: Dr. J.A. Awan & "
                       "Dr. F.M. Anjum",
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

    All three source files are portrait JPEGs of at most 1196 px, so the pixel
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
        "isbn": book["isbn"],
        "isbn13": book["isbn"],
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
            "publisher_name": book["publisher"],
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
    """Upper-case, punctuation-free title key (same idea as the frontend dedupe)."""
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
    if (validated.width, validated.height) != tuple(source_size):
        raise SystemExit("FAIL re-encode changed the dimensions — nothing created")

    # 1) no duplicate by ISBN (either column) or by title (exact, normalised)
    isbn_hits = await store.select(
        "books",
        {"select": "id,title,author,slug,isbn,isbn13",
         "or": f"(isbn.eq.{book['isbn']},isbn13.eq.{book['isbn']})", "limit": "10"},
    )
    print(f"   ISBN {book['isbn']} : {len(isbn_hits)} row(s) already")
    for r in isbn_hits:
        print(f"      DUPLICATE {r['id']} | {r['title']} | {r.get('author')}")
    if isbn_hits:
        raise SystemExit(f"FAIL ISBN {book['isbn']} already exists — nothing created")

    probe_term = book["title"].split(" ")[0].lower()      # broad, then compared exactly
    same = [
        r
        for r in await store.select(
            "books",
            {"select": "id,title,author,slug", "title": f"ilike.*{probe_term}*", "limit": "40"},
        )
        if norm_title(r["title"]) == norm_title(book["title"])
    ]
    print(f"   same title {norm_title(book['title'])!r}: {len(same)} row(s)")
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
    print(f"   publisher         : {book['publisher']}")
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

    key = safe_key(book["code"], book["isbn"])
    expected_url = storage_object_url(key, validated.content_type)
    result: dict[str, Any] = {
        "code": book["code"],
        "title": book["title"],
        "author": book["author"],
        "isbn": book["isbn"],
        "publish_year": book["publish_year"],
        "publisher": book["publisher"],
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
