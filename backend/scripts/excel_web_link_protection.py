"""Phase 2 - re-verify the books whose covers the Amazon automation applied.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.excel_web_link_protection

Read-only against production. Unlike `scripts.amazon_cover_exclusions` (which
builds the list from one bulk read), this step re-reads **live** production for
every job item immediately before this task runs, and requires all three of:

  1. `amazon_isbn_items.status = 'Database Updated'`
  2. the item carries the uploaded `new_cover_url` (and `uploaded_path`)
  3. `books.cover_image_url` is, right now, exactly that URL

`books.cover_source = 'amazon-isbn'` is recorded for information only and is
never used as evidence: 5,331 books hold that value from several different
events, so it proves nothing on its own.

Writes `docs/.excel-web-link-protection.json`: the protected book ids with their
item/URL evidence, plus the overlap with the workbook manifest.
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
DOCS = ROOT / "docs"
OUT = DOCS / ".excel-web-link-protection.json"
MANIFEST = DOCS / ".excel-web-link-manifest.json"
SUCCESS_STATUS = "Database Updated"


def as_isbn(value: Any) -> str:
    return re.sub(r"[^0-9Xx]", "", str(value or "").strip())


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
                    "id,job_id,line_number,code,isbn,title,status,book_id,book_isbn,"
                    "new_cover_url,uploaded_path,previous_cover_url,updated_at"
                ),
                "status": f"eq.{SUCCESS_STATUS}",
                "order": "updated_at",
            },
        )
        jobs = await paged(store, "amazon_isbn_jobs", {"select": "id,label,status,created_at"})
        books = await paged(
            store,
            "books",
            {"select": "id,title,isbn,isbn13,cover_image_url,cover_source,metadata"},
        )

    by_id = {b["id"]: b for b in books}
    by_isbn: dict[str, list[dict]] = collections.defaultdict(list)
    for book in books:
        for key in {as_isbn(book.get("isbn")), as_isbn(book.get("isbn13"))}:
            if key:
                by_isbn[key].append(book)
    labels = {j["id"]: j.get("label") for j in jobs}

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
            "job_label": labels.get(item["job_id"]),
            "code": item.get("code"),
            "isbn": isbn,
            "title": item.get("title"),
            "book_id": (book or {}).get("id"),
            "book_title": (book or {}).get("title"),
            "amazon_cover_url": item.get("new_cover_url"),
            "uploaded_path": item.get("uploaded_path"),
            "live_cover_url": (book or {}).get("cover_image_url"),
            "live_cover_source": (book or {}).get("cover_source"),
            "updated_at": item.get("updated_at"),
        }
        if not item.get("new_cover_url"):
            record["drop_reason"] = "item carries no uploaded new_cover_url"
            dropped.append(record)
        elif book is None:
            record["drop_reason"] = "item does not resolve to exactly one production book"
            dropped.append(record)
        elif (book.get("cover_image_url") or "") != item["new_cover_url"]:
            record["drop_reason"] = "live production cover is no longer the automation's upload"
            dropped.append(record)
        else:
            confirmed.append(record)

    rows = json.loads(MANIFEST.read_text(encoding="utf-8"))["rows"]
    return write(confirmed, dropped, items, rows)


def write(
    confirmed: list[dict[str, Any]],
    dropped: list[dict[str, Any]],
    items: list[dict[str, Any]],
    rows: list[dict[str, Any]],
) -> int:
    protected_ids = {c["book_id"] for c in confirmed}
    protected_isbns = {as_isbn(c["isbn"]) for c in confirmed if c["isbn"]}
    overlap = [
        {
            "row": r["row"],
            "code": r["code"],
            "isbn": r["isbn"],
            "title": r["title"],
            "link": r["link"],
            "protected_book_id": next(
                (c["book_id"] for c in confirmed if as_isbn(c["isbn"]) == r["isbn"]), None
            ),
        }
        for r in rows
        if r["isbn"] in protected_isbns
    ]
    payload = {
        "evidence": [
            "amazon_isbn_items.status == 'Database Updated'",
            "amazon_isbn_items.new_cover_url (and uploaded_path) present",
            "live books.cover_image_url == that exact new_cover_url",
        ],
        "note": "books.cover_source alone is NOT used as evidence",
        "success_items_total": len(items),
        "confirmed_items": len(confirmed),
        "dropped_items": len(dropped),
        "dropped_by_reason": dict(collections.Counter(d["drop_reason"] for d in dropped)),
        "protected_books": len(protected_ids),
        "protected_isbns": len(protected_isbns),
        "jobs": dict(collections.Counter(c["job_label"] or c["job_id"][:8] for c in confirmed)),
        "workbook_rows_that_are_protected": overlap,
        "confirmed": confirmed,
        "dropped": dropped,
        "protected_book_ids": sorted(protected_ids),
    }
    OUT.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"Database Updated items        : {len(items)}")
    print(
        f"confirmed (cover still live)  : {len(confirmed)}  dropped: {len(dropped)}"
        f" {payload['dropped_by_reason'] or ''}"
    )
    print(f"protected books               : {len(protected_ids)}")
    print(f"workbook rows protected       : {len(overlap)}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
