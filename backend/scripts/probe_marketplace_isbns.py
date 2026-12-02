"""Check which stock ISBNs amazon.com actually carries (rate-limited, read-only).

    python -m scripts.probe_marketplace_isbns --limit 40 [--source google] [--yes-amazon]

Picks unverified ISBNs (cover_source not 'amazon-isbn', or no cover) from the
books table, opens amazon.com's ISBN search for each (same limiter the job
uses), and prints whether a product comes back. Nothing is downloaded, uploaded
or written. Stops early if Amazon starts challenging the requests.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.cover_import.amazon import AmazonReader, SourceBlocked  # noqa: E402
from app.services.cover_import.http import client_for  # noqa: E402
from app.services.cover_import.matching import title_similarity  # noqa: E402
from app.services.cover_import.text import snippet  # noqa: E402
from app.services.cover_import.validate import ISBN_RE, clean_isbn  # noqa: E402
from app.core.config import settings  # noqa: E402


async def main(limit: int, source: str, status: str) -> int:
    if not settings.supabase_url:
        print("Supabase is not configured (run from backend/ with .env)")
        return 2
    base = settings.supabase_url.rstrip("/")
    headers = {
        "apikey": settings.supabase_service_role_key,
        "Authorization": f"Bearer {settings.supabase_service_role_key}",
    }
    selected: list[dict] = []
    seen: set[str] = set()
    offset = 0
    async with httpx.AsyncClient(timeout=90) as http:
        while len(selected) < limit and offset < 8000:
            params = {
                "select": "title,isbn,isbn13,cover_source,cover_image_url",
                "order": "id",
                "limit": "1000",
                "offset": str(offset),
            }
            rows = (await http.get(f"{base}/rest/v1/books", params=params, headers=headers)).json()
            if not rows:
                break
            offset += len(rows)
            for row in rows:
                if source == "no-cover":
                    wanted = row.get("cover_source") in (None, "generated")
                else:
                    wanted = row.get("cover_source") == source
                if not wanted:
                    continue
                isbn = clean_isbn(row.get("isbn13")) or clean_isbn(row.get("isbn"))
                if not isbn or isbn in seen:
                    continue
                seen.add(isbn)
                selected.append({**row, "isbn_clean": isbn})
            if len(selected) >= limit:
                break
    isbns = [(r["isbn_clean"], r["title"] or "") for r in selected[:limit]]
    print(f"probing {len(isbns)} ISBNs from source={source} on amazon.com\n")

    limiter = client_for()
    reader = AmazonReader(domain="amazon.com", limiter=limiter)
    found = missing = unrelated = invalid = 0
    results: list[tuple[str, str, str]] = []
    for isbn, title in isbns:
        if limiter.is_blocked("amazon.com"):
            print("Amazon challenged this session — stopping early")
            print(limiter.blocked_reason("amazon.com"))
            break
        try:
            listings = await reader.search(isbn)
        except SourceBlocked as exc:
            print(f"  {isbn} blocked: {exc.reason}")
            break
        if not ISBN_RE.match(isbn):
            invalid += 1
            print(f"  BADISBN {isbn!r:16s} {snippet(title, 42):44s} | not a usable ISBN")
            continue
        if listings:
            similarity = max(title_similarity(title, item.title) for item in listings[:4])
            if similarity < 0.5:
                unrelated += 1
                print(
                    f"  DIFFER  {isbn}  {snippet(title, 42):44s} | {snippet(listings[0].title, 50)}"
                )
                continue
            found += 1
            print(f"  FOUND   {isbn}  {snippet(title, 42):44s} | {snippet(listings[0].title, 50)}")
        else:
            missing += 1
            print(f"  MISS    {isbn}  {snippet(title, 42):44s} | (amazon.com lists no such ISBN)")
    print(
        f"\nfound={found} missing={missing} unrelated={unrelated} bad-isbn={invalid} "
        f"of {found + missing + unrelated + invalid}"
    )
    print(
        "found = amazon.com carries this ISBN and the title agrees; missing = amazon.com has "
        "no such ISBN; unrelated = a page came back but it is a different book; bad-isbn = the "
        "sheet's ISBN is not 10/13 digits (a typo, so it cannot be matched anywhere)."
    )
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--source", default="google", help="cover_source to sample, or 'no-cover'")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.limit, args.source, "")))
