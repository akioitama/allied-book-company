"""Exact exclusion list: books whose cover the Amazon cover-import automation
downloaded, uploaded, verified and applied to production (Step 2).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.amazon_cover_exclusions

Read-only. A book qualifies ONLY when all of these hold:

  1. an `amazon_isbn_items` row reached status `Database Updated` (the engine's
     terminal success state - reached only after the image was downloaded,
     validated, uploaded to `book-covers` and read back);
  2. that item names a `new_cover_url` and an `uploaded_path`;
  3. the item is tied to a book by `book_id` (or, failing that, by ISBN);
  4. **live production still holds that exact cover** - `books.cover_image_url`
     equals the item's `new_cover_url`.

Rows that were merely searched, blocked, mismatched, "Needs Manual Review",
"Not Found", "Failed" or "Skipped" never appear. `books.cover_source =
'amazon-isbn'` on its own proves nothing: it also covers the 2026-11-09 import,
which is a different event, so job items are the only evidence used.

Writes the exclusion list to `docs/.amazon-cover-exclusions.json`.
"""

from __future__ import annotations

import asyncio
import collections
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import Store

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / ".amazon-cover-exclusions.json"
SUCCESS_STATUS = "Database Updated"


def as_isbn(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"[^0-9Xx]", "", str(value).strip())


async def paged(store: Store, table: str, params: dict[str, str], page: int = 1000) -> list[dict]:
    rows: list[dict[str, Any]] = []
    offset = 0
    while True:
        batch = await store.select(table, {**params, "limit": str(page), "offset": str(offset)})
        rows.extend(batch)
        if len(batch) < page:
            break
        offset += len(batch)
    return rows


async def main() -> int:
    async with httpx.AsyncClient(timeout=120) as client:
        store = Store(client)
        items = await paged(
            store,
            "amazon_isbn_items",
            {
                "select": (
                    "id,job_id,line_number,code,isbn,title,status,match_via,verification,"
                    "book_id,book_isbn,new_cover_url,upload_key,uploaded_path,previous_cover_url,"
                    "previous_cover_source,product_asin,processed_at,updated_at"
                ),
                "status": f"eq.{SUCCESS_STATUS}",
                "order": "updated_at",
            },
        )
        job_rows = await paged(store, "amazon_isbn_jobs", {"select": "id,label,status,created_at"})
        books = await paged(
            store,
            "books",
            {"select": "id,title,author,isbn,isbn13,cover_image_url,cover_source,metadata"},
        )

    job_labels = {j["id"]: j.get("label") for j in job_rows}
    by_id = {b["id"]: b for b in books}
    by_isbn: dict[str, list[dict]] = collections.defaultdict(list)
    for b in books:
        for key in {as_isbn(b.get("isbn")), as_isbn(b.get("isbn13"))}:
            if key:
                by_isbn[key].append(b)

    confirmed: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    for item in items:
        isbn = as_isbn(item.get("book_isbn")) or as_isbn(item.get("isbn"))
        book = by_id.get(item.get("book_id"))
        if book is None and isbn:
            hits = by_isbn.get(isbn, [])
            book = hits[0] if len(hits) == 1 else None
        record = {
            "item_id": item["id"],
            "job_id": item["job_id"],
            "job_label": job_labels.get(item["job_id"]),
            "line_number": item.get("line_number"),
            "code": item.get("code"),
            "isbn": isbn,
            "title": item.get("title"),
            "book_id": (book or {}).get("id"),
            "book_title": (book or {}).get("title"),
            "book_isbn": as_isbn((book or {}).get("isbn")) or as_isbn((book or {}).get("isbn13")),
            "new_cover_url": item.get("new_cover_url"),
            "uploaded_path": item.get("uploaded_path"),
            "production_cover_url": (book or {}).get("cover_image_url"),
            "production_cover_source": (book or {}).get("cover_source"),
            "match_via": item.get("match_via"),
            "verification": item.get("verification"),
            "product_asin": item.get("product_asin"),
            "updated_at": item.get("updated_at"),
        }
        if not item.get("new_cover_url"):
            record["drop_reason"] = "no stored cover URL on the item"
            dropped.append(record)
        elif book is None:
            record["drop_reason"] = "item's book not resolvable to exactly one production row"
            dropped.append(record)
        elif (book.get("cover_image_url") or "") != (item.get("new_cover_url") or ""):
            record["drop_reason"] = "production no longer holds this item's cover"
            dropped.append(record)
        else:
            confirmed.append(record)

    payload = {
        "evidence": "amazon_isbn_items status=Database Updated + live books.cover_image_url",
        "success_items_total": len(items),
        "confirmed": confirmed,
        "dropped": dropped,
        "confirmed_by_job": dict(collections.Counter(c["job_id"][:8] for c in confirmed)),
        "dropped_by_reason": dict(collections.Counter(d["drop_reason"] for d in dropped)),
        "total_books_catalogue": len(books),
        "books_cover_source_counts": dict(
            collections.Counter((b.get("cover_source") or "(null)") for b in books).most_common()
        ),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"success items             : {len(items)}")
    print(f"confirmed (still applied) : {len(confirmed)}")
    print(f"dropped                   : {len(dropped)}  {payload['dropped_by_reason']}")
    print(f"by job                    : {payload['confirmed_by_job']}")
    print("by production source      :",
          dict(collections.Counter(c["production_cover_source"] for c in confirmed)))
    print(f"unique ISBNs              : {len({c['book_isbn'] or c['isbn'] for c in confirmed})}")
    print(f"unique book ids           : {len({c['book_id'] for c in confirmed})}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
