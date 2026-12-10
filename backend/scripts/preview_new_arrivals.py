"""Read-only: reproduce the home "New Arrivals" shelf exactly as the site does.

Mirrors `listNewArrivals` in frontend/src/lib/books/supabase-books.ts:
  curated picks (ISBN) -> then the 40 most recent rows with a stored cover,
  filtered by hasProperCover / school ISBN / HIDDEN_NEW_ARRIVAL_TITLES,
  capped at 10.

`--hidden` takes extra titles to hide, so a proposed change can be previewed
before anything is written.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app.services.cover_import.store import Store  # noqa: E402

CURATED_ISBNS = ("9780128113554", "9780470093160", "9781784878979")
HIDDEN = [
    "cmake best practices",
    "functional foods and their implications for health promotion",
    "handbook of obstetrics gyneacology protocols",
    "five nights at freddy s fazbear frights graphic novel collection",
    "basis of pediatrics 12th ed",
]

COLUMNS = (
    "id,slug,title,author,isbn,isbn13,stock,price_cents,cover_image_url,"
    "category_id,subject,sub_subject,created_at"
)


def key(title: str) -> str:
    out = "".join(ch if ch.isalnum() else " " for ch in title.lower())
    return " ".join(out.split())


def has_proper_cover(url: str | None) -> bool:
    return bool(url) and "/book-covers/" in url and "/storage/" in url


def is_hidden(title: str, extra: list[str]) -> bool:
    k = key(title)
    return any(k.startswith(h) for h in HIDDEN + extra)


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--hidden", nargs="*", default=[], help="extra titles to hide")
    args = parser.parse_args()

    async with httpx.AsyncClient(
        timeout=90, headers={"User-Agent": "AlliedBookCoAudit/1.0"}
    ) as client:
        store = Store(client)

        curated = []
        for isbn in CURATED_ISBNS:
            rows = await store.select(
                "books",
                {"select": COLUMNS, "or": f"(isbn13.eq.{isbn},isbn.eq.{isbn})", "limit": "5"},
            )
            available = [r for r in rows if has_proper_cover(r.get("cover_image_url")) and (r.get("stock") or 0) > 0]
            if available:
                curated.append(available[0])

        recent = await store.select(
            "books",
            {
                "select": COLUMNS,
                "cover_image_url": "ilike.*/book-covers/*",
                "order": "created_at.desc",
                "limit": "40",
            },
        )

        shelf = list(curated)
        seen_ids = {b["id"] for b in shelf}
        seen_titles = {key(b["title"]) for b in shelf}
        for row in recent:
            if len(shelf) >= 10:
                break
            if not has_proper_cover(row.get("cover_image_url")):
                continue
            if is_hidden(row["title"], args.hidden):
                continue
            k = key(row["title"])
            if row["id"] in seen_ids or k in seen_titles:
                continue
            seen_ids.add(row["id"])
            seen_titles.add(k)
            shelf.append(row)

        print(f"shelf size: {len(shelf)}")
        for i, book in enumerate(shelf, 1):
            print(
                f"  {i:2d}. {(book['created_at'] or '')[:10]}  "
                f"stock={book['stock']}  PKR {(book['price_cents'] or 0)/100:.0f}  "
                f"{book['title'][:58]}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
