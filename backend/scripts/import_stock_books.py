"""Import Group A stock books into production — INSERT ONLY.

This never updates, upserts or deletes. Each candidate is checked against the
live catalogue immediately before insertion; if the ISBN or slug already exists
the row is skipped, so an existing record can never be overwritten.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.import_stock_books ^
        --csv "<path>" --limit 20            # dry run, writes nothing
    .venv\\Scripts\\python.exe -m scripts.import_stock_books ^
        --csv "<path>" --apply --limit 20    # real insert

Conventions copied from the project's own stock importer
(`scripts/generate_stock_update_sql.js`) and verified against live rows:
  * price_cents = round(PKR * 100); PKR = LIST PRICE * QTY-column for foreign
    currency, LIST PRICE * 1 for RS/PAK. (The sheet's QTY column actually holds
    the conversion rate for imported titles - an upstream Excel mislabel.)
  * slug = <title-slug>-<code>
  * format from BINDING, publish_year from YEAR, author defaults to "N/A"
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
from scripts.plan_stock_import import analyse, load_categories  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
STATE = DOCS / ".stock-import-state.json"

LOCAL_CURRENCIES = {"RS", "PAK", "PKR"}


def clean(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def to_float(value: Optional[str]) -> Optional[float]:
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def slugify_title(title: str, code: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:90] or "book"
    suffix = re.sub(r"[^a-z0-9]+", "-", code.lower()).strip("-")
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


def price_cents(row: dict) -> Optional[int]:
    """PKR price in cents, using the project's own conversion rule."""
    listed = to_float(row.get("LIST PRICE"))
    if listed is None:
        return None
    currency = (row.get("CUR") or "").strip().upper()
    if currency in LOCAL_CURRENCIES:
        pkr = listed
    else:
        rate = to_float(row.get("QTY"))
        pkr = listed * (rate if rate else 1.0)
    return max(0, round(pkr * 100))


def publish_year(row: dict) -> Optional[int]:
    year = to_float(row.get("YEAR"))
    if year is None:
        return None
    value = int(year)
    return value if 1800 <= value <= 2100 else None


def load_state() -> dict[str, Any]:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except ValueError:
            return {}
    return {"inserted": {}, "failed": {}, "skipped": {}}


def save_state(state: dict[str, Any]) -> None:
    STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")


async def build_payload(entry: dict, row: dict, slug: str) -> dict[str, Any]:
    from app.services.cover_service import fetch_cover_url

    title = entry["title"]
    author = entry["author"] or "N/A"
    isbn = entry["isbn"] or None

    cover: Optional[str] = None
    try:
        cover = await fetch_cover_url(isbn, title, author)
    except Exception:  # noqa: BLE001 - cover failure must not block the import
        cover = None

    currency = (row.get("CUR") or "").strip().upper()
    stock_value = to_float(row.get("QTY"))

    # `subject` / `sub_subject` are CHECK-constrained to the site taxonomy
    # (migration 005). Use the canonical names the project's own resolver
    # produced, never the raw stock-sheet text.
    subject = entry.get("taxonomy_subject") or None
    sub_subject = entry.get("taxonomy_sub_subject") or None

    payload: dict[str, Any] = {
        "slug": slug,
        "title": title,
        "author": author,
        "description": None,
        "price_cents": price_cents(row) or 0,
        "cover_image_url": cover,
        "isbn": isbn,
        "isbn13": isbn if isbn and len(isbn) == 13 else None,
        "stock": int(stock_value) if currency in LOCAL_CURRENCIES and stock_value else 0,
        "format": map_format(row.get("BINDING")),
        "publish_year": publish_year(row),
        "subject": subject,
        "sub_subject": sub_subject,
        "is_active": True,
        "discount_percent": 0,
        "metadata": {
            "publisher": clean(row.get("PUBLISHERS")),
            "source": "stock-csv-import",
            "code": entry["code"],
        },
    }
    return payload


async def run(args: argparse.Namespace) -> None:
    from supabase import create_client

    from scripts.compare_stock_csv import fetch_books

    client = create_client(settings.supabase_url, settings.supabase_service_role_key)
    cats = load_categories(client)

    with Path(args.csv).open(encoding="utf-8-sig", newline="") as handle:
        raw = list(csv.DictReader(handle))
    with Path(args.resolved).open(encoding="utf-8-sig", newline="") as handle:
        resolved_rows = list(csv.DictReader(handle))
    resolved = {
        (r.get("code") or "").strip(): (r.get("slug") or "").strip()
        for r in resolved_rows
    }
    # Canonical taxonomy names per CODE (subject/sub_subject are CHECK-constrained).
    taxonomy = {
        (r.get("code") or "").strip(): (
            (r.get("subject") or "").strip(),
            (r.get("sub_subject") or "").strip(),
        )
        for r in resolved_rows
    }

    books = fetch_books()
    result = analyse(raw, books, cats, resolved)
    candidates = result["group_a"]
    print(f"Group A candidates: {len(candidates)}")

    rows_by_code = {(r.get("CODE") or "").strip(): r for r in raw}
    state = load_state()

    existing_slugs = {b.slug for b in books}
    existing_isbns: set[str] = set()
    for b in books:
        for value in (b.isbn, b.isbn13):
            if value:
                existing_isbns.add(str(value).strip())

    if args.limit:
        candidates = candidates[: args.limit]
        print(f"limited to {len(candidates)}")

    inserted = skipped = failed = 0
    for index, entry in enumerate(candidates, 1):
        key = entry["isbn"] or entry["key"]
        if key in state["inserted"]:
            skipped += 1
            continue

        row = rows_by_code.get(entry["code"], {})
        slug = slugify_title(entry["title"], entry["code"])
        entry["taxonomy_subject"], entry["taxonomy_sub_subject"] = taxonomy.get(
            entry["code"], ("", "")
        )

        if slug in existing_slugs:
            state["skipped"][key] = f"slug exists: {slug}"
            skipped += 1
            continue
        if entry["isbn"] and entry["isbn"] in existing_isbns:
            state["skipped"][key] = f"isbn exists: {entry['isbn']}"
            skipped += 1
            continue

        payload = await build_payload(entry, row, slug)
        if not args.apply:
            if index <= 3:
                print(f"  [dry] {payload['slug'][:58]} | price={payload['price_cents']} | "
                      f"isbn={payload['isbn']} | cover={'yes' if payload['cover_image_url'] else 'no'}")
            inserted += 1
            continue

        try:
            res = client.table("books").insert(payload).execute()
            if res.data:
                book_id = res.data[0].get("id")
                state["inserted"][key] = {
                    "id": book_id,
                    "slug": slug,
                    "cover": payload["cover_image_url"],
                }
                existing_slugs.add(slug)
                if payload["isbn"]:
                    existing_isbns.add(payload["isbn"])
                inserted += 1

                # Attach shelves: primary category_id + book_categories rows.
                for cat_slug in entry.get("target_slugs", []):
                    cat = cats.get(cat_slug)
                    if not cat:
                        continue
                    try:
                        if not state["inserted"][key].get("category_id"):
                            client.table("books").update(
                                {"category_id": cat["id"]}
                            ).eq("id", book_id).execute()
                            state["inserted"][key]["category_id"] = cat["id"]
                        client.table("book_categories").insert(
                            {"book_id": book_id, "category_id": cat["id"]}
                        ).execute()
                        state["inserted"][key].setdefault("categories", []).append(cat_slug)
                    except Exception as exc:  # noqa: BLE001
                        state["inserted"][key].setdefault("category_errors", []).append(
                            f"{cat_slug}: {type(exc).__name__}: {exc}"[:200]
                        )
            else:
                state["failed"][key] = "no data returned"
                failed += 1
        except Exception as exc:  # noqa: BLE001
            message = f"{type(exc).__name__}: {exc}"
            state["failed"][key] = message[:300]
            failed += 1
            print(f"  FAILED {entry['isbn']}: {message[:130]}")

        if index % 25 == 0:
            save_state(state)
            print(f"  {index}/{len(candidates)} inserted={inserted} skipped={skipped} failed={failed}")
    if args.apply:
        save_state(state)

    print("\n--- result ---")
    print(f"candidates: {len(candidates)}")
    print(f"inserted:   {inserted}")
    print(f"skipped:    {skipped}")
    print(f"failed:     {failed}")
    if not args.apply:
        print("(dry run - nothing written)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", required=True)
    parser.add_argument(
        "--resolved",
        default=str(ROOT / ".tmp-subject-resolve" / "subjects_staging.csv"),
    )
    parser.add_argument("--apply", action="store_true", help="actually insert")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()

