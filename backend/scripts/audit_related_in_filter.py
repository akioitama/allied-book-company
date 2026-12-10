"""Catalogue-wide audit: which books hit the PostgREST `in.(...)` URL limit?

Replicates `getRelatedBooks` -> `booksBySharedCategories` exactly:
  category_ids = this book's book_categories rows (else books.category_id)
  candidates   = distinct book_ids sharing >= 1 of those categories, minus self
and measures the URL that the ORIGINAL code built for `books?id=in.(...)`.

Read-only. Writes a CSV of every affected book.
"""

from __future__ import annotations

import asyncio
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app.services.cover_import.store import Store  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "book-pages-in-filter-audit.csv"

# Measured on production: 200 at this URL length, 400 one step beyond.
FAIL_AT_CHARS = 24995
CHUNK = 100

# Non-id URL overhead: base URL + `?select=<LIST_COLUMNS>&id=in.(...)`.
# Derived from a real request (robotics: 758 ids -> 29,636 chars).
URL_OVERHEAD = 29636 - 758 * 37


async def fetch_all(store: Store, table: str, select: str) -> list[dict]:
    rows, off = [], 0
    while True:
        page = await store.select(
            table,
            {"select": select, "order": "id", "limit": "1000", "offset": str(off)},
        )
        rows += page
        if len(page) < 1000:
            break
        off += len(page)
    return rows


async def main() -> int:
    async with httpx.AsyncClient(
        timeout=180, headers={"User-Agent": "AlliedBookCoAudit/1.0"}
    ) as client:
        store = Store(client)

        books = await fetch_all(store, "books", "id,slug,title,is_active,category_id")
        links = await fetch_all(store, "book_categories", "book_id,category_id")
        print(f"books: {len(books)}   book_categories: {len(links)}")

        cats_by_book: dict[str, set[str]] = {}
        books_by_cat: dict[str, set[str]] = {}
        for l in links:
            bid, cid = l.get("book_id"), l.get("category_id")
            if not bid or not cid:
                continue
            cats_by_book.setdefault(bid, set()).add(cid)
            books_by_cat.setdefault(cid, set()).add(bid)

        affected = []
        for b in books:
            bid = b["id"]
            cat_ids = cats_by_book.get(bid) or (
                {b["category_id"]} if b.get("category_id") else set()
            )
            if not cat_ids:
                continue
            candidates: set[str] = set()
            for cid in cat_ids:
                candidates |= books_by_cat.get(cid, set())
            candidates.discard(bid)
            if not candidates:
                continue

            # The URL the original code asked PostgREST for. A 36-char UUID is
            # percent-encoded to 36 characters (hyphens are not escaped), and the
            # request also carries the long LIST_COLUMNS select (~1k characters)
            # plus the base URL — measured, not estimated: the robotics book's
            # 758 ids produced a 29,636-character URL.
            url_chars = len(candidates) * 37 + URL_OVERHEAD
            # Two independent limits: the URL length, and the server's 1000-row
            # cap on the earlier `book_categories` read, which silently truncated
            # the link set for the busiest shelves.
            if url_chars >= FAIL_AT_CHARS or len(candidates) > 1000:
                affected.append(
                    {
                        "book_id": bid,
                        "slug": b["slug"],
                        "title": b["title"],
                        "is_active": b["is_active"],
                        "categories": len(cat_ids),
                        "candidates": len(candidates),
                        "url_chars": url_chars,
                    }
                )

        affected.sort(key=lambda r: -r["url_chars"])
        print(f"\nbooks whose related-books URL exceeds the limit: {len(affected)}")
        print(f"  of which active: {sum(1 for r in affected if r['is_active'])}")
        for r in affected[:15]:
            print(f"   {r['url_chars']:>7} chars  cands={r['candidates']:>4}  {r['title'][:58]}")

        OUT.parent.mkdir(parents=True, exist_ok=True)
        with OUT.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(affected[0].keys()) if affected else
                               ["book_id", "slug", "title", "is_active", "categories",
                                "candidates", "url_chars"])
            w.writeheader()
            w.writerows(affected)
        print(f"\nwritten: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
