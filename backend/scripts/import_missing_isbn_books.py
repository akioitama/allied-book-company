"""Import the valid-ISBN stock books that are missing from the website.

INSERT ONLY. Never updates, upserts or deletes a book. Each candidate is
re-checked against the live catalogue (ISBN, ISBN-13 and slug) immediately before
insertion, so an existing record can never be overwritten.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.import_missing_isbn_books ^
        --csv "<path>"                          # dry run, writes nothing
    .venv\\Scripts\\python.exe -m scripts.import_missing_isbn_books ^
        --csv "<path>" --apply                  # real insert

Scope is exactly the "valid ISBN" band of the two-way audit
(`scripts/audit_csv_vs_website.py`): CSV books whose ISBN passes the checksum
test and which no website book claims. Invalid, empty and title-only rows are out
of scope and are left for manual review.

Conventions are copied from the project's own stock importer
(`scripts/import_stock_books.py` + `scripts/generate_stock_update_sql.js`) and
were re-verified against live rows before use:
  * price_cents = round(PKR * 100); PKR = LIST PRICE * QTY for foreign currency,
    LIST PRICE for RS/PAK. The sheet's QTY column holds the FX rate for imported
    titles - it is NEVER a stock quantity.
  * slug = <title-slug>-<code>; metadata {sku, pak_rs, source_price,
    conversion_rate, source_currency, publisher_name, bind_raw, subject,
    sub_subject}; metadata.source = "stock-csv-import".
  * School rows (CATEGORY = "BOOKS FOR SCHOOL") copy the existing Pearson /
    School e-book rows: school_section = true.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import re
import sys
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from scripts.compare_stock_csv import (  # noqa: E402
    fetch_books,
    normalise_isbn,
    title_author_key,
)

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
STATE = DOCS / ".missing-isbn-import-state.json"
RESOLVED = ROOT / ".tmp-subject-resolve" / "subjects_staging.csv"

LOCAL_CURRENCIES = {"RS", "PAK", "PKR"}
SCHOOL_CATEGORY = "BOOKS FOR SCHOOL"
SCHOOL_SHELF_PREFIX = "books-for-school"

CURRENCY_CODES = {
    "$": "USD",
    "£": "GBP",
    "€": "EUR",
    "IRS": "INR",
    "RS": "PKR",
    "PAK": "PKR",
    "PKR": "PKR",
}


def clean(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def to_float(value: Optional[Any]) -> Optional[float]:
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def slugify_title(title: str, code: str) -> str:
    """Same rule as `import_stock_books.slugify_title`."""
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:90] or "book"
    suffix = re.sub(r"[^a-z0-9]+", "-", (code or "").lower()).strip("-")
    return f"{base}-{suffix}" if suffix else base


def map_format(binding: Optional[str]) -> str:
    b = (binding or "").strip().upper()
    if b in ("HB", "H/C", "HARD", "HARDBACK", "HARDCOVER"):
        return "hardcover"
    if b in ("PB", "P/B", "SOFT", "PAPERBACK"):
        return "paperback"
    if b in ("EB", "EBOOK", "E-BOOK"):
        return "ebook"
    return "other"


def publish_year(row: dict) -> Optional[int]:
    year = to_float(row.get("YEAR"))
    if year is None:
        return None
    value = int(year)
    return value if 1800 <= value <= 2100 else None


def pak_rupees(row: dict) -> Optional[float]:
    """PKR value of the sheet's LIST PRICE, using the sheet's own conversion."""
    listed = to_float(row.get("LIST PRICE"))
    if listed is None:
        return None
    currency = (row.get("CUR") or "").strip().upper()
    if currency in LOCAL_CURRENCIES:
        return listed
    rate = to_float(row.get("QTY"))
    return listed * (rate if rate else 1.0)


def price_cents(row: dict) -> Optional[int]:
    pkr = pak_rupees(row)
    return None if pkr is None else max(0, round(pkr * 100))


def local_stock(row: dict) -> int:
    """Stock only when the sheet's QTY is a real quantity.

    For foreign titles QTY holds the FX rate (314.55, 422.90...), so it must
    never become stock; those rows come in at 0.
    """
    currency = (row.get("CUR") or "").strip().upper()
    if currency not in LOCAL_CURRENCIES:
        return 0
    qty = to_float(row.get("QTY"))
    return int(qty) if qty and qty > 0 else 0


def load_state() -> dict[str, Any]:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except ValueError:
            return {}
    return {"inserted": {}, "failed": {}, "skipped": {}}


def save_state(state: dict[str, Any]) -> None:
    STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")


def load_shelf_map() -> dict[str, dict[str, str]]:
    """CODE -> {slug, subject, sub_subject} from the project's own resolver."""
    if not RESOLVED.exists():
        raise SystemExit(
            f"resolved shelf file not found: {RESOLVED}\n"
            "Run scripts/build_subject_catalog.js first (see README)."
        )
    out: dict[str, dict[str, str]] = {}
    with RESOLVED.open(encoding="utf-8-sig", newline="") as handle:
        for r in csv.DictReader(handle):
            code = (r.get("code") or "").strip()
            if not code or code in out:
                continue
            out[code] = {
                "slug": (r.get("slug") or "").strip(),
                "subject": (r.get("subject") or "").strip(),
                "sub_subject": (r.get("sub_subject") or "").strip(),
            }
    return out


def select_candidates(raw: list[dict], books: list, shelves: dict) -> dict[str, Any]:
    """The valid-ISBN CSV books that no website book claims."""
    web_isbns: set[str] = set()
    web_titles: set[str] = set()
    web_slugs: set[str] = set()
    for b in books:
        for value in (b.isbn, b.isbn13):
            norm, status = normalise_isbn(value)
            if norm and status in ("isbn13", "isbn10"):
                web_isbns.add(norm)
        web_titles.add(title_author_key(b.title, b.author))
        web_slugs.add(b.slug)

    by_isbn: dict[str, dict] = {}
    off_scope = {"empty": 0, "invalid": 0, "title_only_missing": 0}
    for line_no, r in enumerate(raw, start=2):
        title = (r.get("TITLE") or "").strip()
        isbn_raw = (r.get("ISBN") or "").strip()
        if not title and not isbn_raw:
            continue
        norm, status = normalise_isbn(isbn_raw)
        if status not in ("isbn13", "isbn10"):
            off_scope["empty" if status == "empty" else "invalid"] += 1
            if title_author_key(title, r.get("AUTHOR")) not in web_titles:
                off_scope["title_only_missing"] += 1
            continue
        if norm in web_isbns:
            continue
        entry = by_isbn.get(norm)
        if entry is None:
            entry = {
                "isbn": norm,
                "isbn_raw": isbn_raw,
                "title": title,
                "author": (r.get("AUTHOR") or "").strip(),
                "first_row": r,
                "rows": [],
                "codes": [],
                "shelf_slugs": [],
                "taxonomy": [],
                "school": False,
            }
            by_isbn[norm] = entry
        entry["rows"].append(line_no)
        code = (r.get("CODE") or "").strip()
        if code and code not in entry["codes"]:
            entry["codes"].append(code)
        shelf = shelves.get(code, {})
        slug = shelf.get("slug", "")
        # Authority is category OR shelf, exactly as `plan_stock_import` decides.
        if (r.get("CATEGORY") or "").strip().upper() == SCHOOL_CATEGORY:
            entry["school"] = True
        if slug.startswith(SCHOOL_SHELF_PREFIX):
            entry["school"] = True
        if slug and slug not in entry["shelf_slugs"]:
            entry["shelf_slugs"].append(slug)
            entry["taxonomy"].append((shelf.get("subject"), shelf.get("sub_subject")))

    return {
        "candidates": list(by_isbn.values()),
        "off_scope": off_scope,
        "web_slugs": web_slugs,
        "web_isbns": web_isbns,
    }


def build_payload(
    entry: dict,
    row: dict,
    slug: str,
    cover: Optional[str],
) -> dict[str, Any]:
    currency = (row.get("CUR") or "").strip().upper()
    code = entry["codes"][0] if entry["codes"] else ""
    pkr = pak_rupees(row)
    rate = to_float(row.get("QTY")) if currency not in LOCAL_CURRENCIES else None
    subject, sub_subject = entry["taxonomy"][0] if entry["taxonomy"] else (None, None)

    metadata: dict[str, Any] = {
        "source_price": to_float(row.get("LIST PRICE")),
        "publisher_name": clean(row.get("PUBLISHERS")),
        "source_currency": CURRENCY_CODES.get(currency, clean(row.get("CUR"))),
        "source": "stock-csv-import",
    }
    if code:
        metadata["sku"] = code
    if pkr is not None:
        metadata["pak_rs"] = round(pkr, 4)
    if rate:
        metadata["conversion_rate"] = rate
    if clean(row.get("BINDING")):
        metadata["bind_raw"] = row["BINDING"].strip()
    if clean(row.get("SUBJECT")):
        metadata["subject"] = row["SUBJECT"].strip()
        metadata["sub_subject"] = row["SUBJECT"].strip()
    if entry["school"]:
        # Mirrors the existing Pearson / School e-book rows.
        metadata["school_section"] = True

    isbn = entry["isbn"]
    return {
        "slug": slug,
        "title": entry["title"],
        "author": entry["author"] or "N/A",
        "description": None,
        "price_cents": price_cents(row) or 0,
        "cover_image_url": cover,
        "isbn": isbn,
        "isbn13": isbn if len(isbn) == 13 else None,
        "stock": local_stock(row),
        "format": map_format(row.get("BINDING")),
        "publish_year": publish_year(row),
        "subject": subject or None,
        "sub_subject": sub_subject or None,
        "is_active": True,
        "discount_percent": 0,
        "metadata": metadata,
    }


async def resolve_cover(entry: dict) -> Optional[str]:
    from app.services.cover_service import fetch_cover_url

    try:
        return await fetch_cover_url(
            entry["isbn"], entry["title"], entry["author"] or "N/A"
        )
    except Exception:  # noqa: BLE001 - a cover failure must not block the import
        return None


async def run(args: argparse.Namespace) -> None:
    from supabase import create_client

    client = create_client(settings.supabase_url, settings.supabase_service_role_key)

    with Path(args.csv).open(encoding="utf-8-sig", newline="") as handle:
        raw = list(csv.DictReader(handle))
    shelves = load_shelf_map()
    cats = {
        c["slug"]: c
        for c in client.table("categories").select("id,slug,name").limit(1000).execute().data
    }
    books = fetch_books()

    plan = select_candidates(raw, books, shelves)
    candidates = sorted(plan["candidates"], key=lambda e: e["rows"][0])
    print(f"website books now:                {len(books)}")
    print(f"valid-ISBN books missing on site: {len(candidates)}")
    print(f"out of scope - empty ISBN:        {plan['off_scope']['empty']}")
    print(f"out of scope - invalid ISBN:      {plan['off_scope']['invalid']}")
    print(f"  of which title+author unmatched:{plan['off_scope']['title_only_missing']}")

    if args.limit:
        candidates = candidates[: args.limit]
        print(f"limited to {len(candidates)}")

    state = load_state()
    existing_slugs = set(plan["web_slugs"])
    existing_isbns = set(plan["web_isbns"])

    inserted = skipped = failed = planned = 0
    for index, entry in enumerate(candidates, 1):
        key = entry["isbn"]
        if key in state["inserted"]:
            skipped += 1
            continue

        row = entry["first_row"]
        code = entry["codes"][0] if entry["codes"] else ""
        base_slug = slugify_title(entry["title"], code)
        # Never take a slug that is already in use (titles can repeat).
        slug, suffix = base_slug, 2
        while slug in existing_slugs:
            slug = f"{base_slug}-{suffix}"
            suffix += 1

        if entry["isbn"] in existing_isbns:
            state["skipped"][key] = f"isbn exists: {entry['isbn']}"
            skipped += 1
            continue

        unknown = [s for s in entry["shelf_slugs"] if s not in cats]
        if not entry["shelf_slugs"] and args.school_shelf and entry["school"]:
            # School rows with no resolver slug (the Pearson eBooks section) fall
            # back to the single School shelf every other School e-book uses.
            entry["shelf_slugs"] = [args.school_shelf]
            entry["taxonomy"] = [("Books for School", "Books for Children")]
            unknown = []
        if not entry["shelf_slugs"] or unknown:
            state["skipped"][key] = f"unshelved: {unknown or 'no resolver slug'}"
            skipped += 1
            print(f"  SKIP (no shelf) {entry['isbn']}: {entry['title'][:60]}")
            continue

        if not args.apply:
            payload = build_payload(entry, row, slug, None)
            planned += 1
            print(
                f"  [dry] {payload['isbn']} | {payload['price_cents']:>10} | "
                f"stock={payload['stock']} | {payload['format']:9s} | "
                f"{(payload['subject'] or '-')[:22]:22s} | "
                f"{','.join(entry['shelf_slugs'])[:46]}"
            )
            continue

        cover = await resolve_cover(entry)
        payload = build_payload(entry, row, slug, cover)
        try:
            res = client.table("books").insert(payload).execute()
        except Exception as exc:  # noqa: BLE001
            message = f"{type(exc).__name__}: {exc}"
            state["failed"][key] = message[:300]
            failed += 1
            print(f"  FAILED {entry['isbn']}: {message[:130]}")
            continue

        if not res.data:
            state["failed"][key] = "no data returned"
            failed += 1
            continue

        book_id = res.data[0].get("id")
        existing_slugs.add(slug)
        existing_isbns.add(entry["isbn"])
        inserted += 1
        record: dict[str, Any] = {
            "id": book_id,
            "slug": slug,
            "title": payload["title"],
            "cover": cover,
            "categories": [],
            "category_errors": [],
        }
        state["inserted"][key] = record

        # Shelves: primary category_id + one book_categories row per shelf.
        try:
            client.table("books").update(
                {"category_id": cats[entry["shelf_slugs"][0]]["id"]}
            ).eq("id", book_id).execute()
            record["category_id"] = cats[entry["shelf_slugs"][0]]["id"]
        except Exception as exc:  # noqa: BLE001
            record["category_errors"].append(f"category_id: {type(exc).__name__}: {exc}"[:200])

        for shelf_slug in entry["shelf_slugs"]:
            try:
                client.table("book_categories").insert(
                    {"book_id": book_id, "category_id": cats[shelf_slug]["id"]}
                ).execute()
                record["categories"].append(shelf_slug)
            except Exception as exc:  # noqa: BLE001
                record["category_errors"].append(
                    f"{shelf_slug}: {type(exc).__name__}: {exc}"[:200]
                )

        print(
            f"  [{index}/{len(candidates)}] + {payload['isbn']} | "
            f"{payload['price_cents']:>10} | stock={payload['stock']} | "
            f"cover={'Y' if cover else 'N'} | {slug[:46]}"
        )
        if index % 10 == 0:
            save_state(state)

    if args.apply:
        save_state(state)
        print(f"\nstate written: {STATE}")

    print("\n--- result ---")
    print(f"candidates:   {len(candidates)}")
    if args.apply:
        print(f"inserted:     {inserted}")
    else:
        print(f"would insert: {planned}")
    print(f"skipped:      {skipped}")
    if args.apply:
        print(f"failed:       {failed}")
    if not args.apply:
        print("(dry run - nothing written)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", required=True, help="path to the stock CSV")
    parser.add_argument("--apply", action="store_true", help="actually insert")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument(
        "--school-shelf",
        default="books-for-school--books-for-children",
        help="shelf for School rows the resolver leaves unmapped (Pearson eBooks)",
    )
    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
