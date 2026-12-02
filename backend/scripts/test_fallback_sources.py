"""Measure the fallback on real, unresolved ISBNs — the accuracy gate before bulk.

    python -m scripts.test_fallback_sources --limit 30
    python -m scripts.test_fallback_sources --limit 30 --openlibrary

Takes ISBNs that are genuinely unresolved in the catalogue (books whose cover
does not come from a marketplace: Google-hosted, Open Library, branded, or
missing), runs the multi-source resolver on each, and prints per-ISBN results
plus a summary with the actual success rate.

**It never downloads an image, uploads anything or writes to `books`.** It only
reports what each source offered and how ISBN verification went.

`--openlibrary` enables that source for this measurement only (it stays off in
the application until its usage terms are confirmed).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections import Counter
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_PREFER = {
    "google": ("google",),
    "no-cover": (None, "generated"),
    "openlibrary": ("openlibrary",),
}


async def pick_isbns(limit: int, prefer: str) -> list[dict]:
    from app.core.config import settings
    from app.services.cover_import.validate import clean_isbn

    base = settings.supabase_url.rstrip("/")
    headers = {
        "apikey": settings.supabase_service_role_key,
        "Authorization": f"Bearer {settings.supabase_service_role_key}",
    }
    wanted = _PREFER[prefer]
    picked: list[dict] = []
    seen: set[str] = set()
    offset = 0
    async with httpx.AsyncClient(timeout=90) as client:
        while len(picked) < limit and offset < 8000:
            rows = (
                await client.get(
                    f"{base}/rest/v1/books",
                    params={
                        "select": "title,author,isbn,isbn13,cover_source,metadata",
                        "order": "id",
                        "limit": "1000",
                        "offset": str(offset),
                    },
                    headers=headers,
                )
            ).json()
            if not rows:
                break
            offset += len(rows)
            for row in rows:
                if row.get("cover_source") not in wanted:
                    continue
                isbn = clean_isbn(row.get("isbn13")) or clean_isbn(row.get("isbn"))
                if not isbn or len(isbn) not in (10, 13) or isbn in seen:
                    continue
                seen.add(isbn)
                picked.append(
                    {
                        "isbn": isbn,
                        "title": row.get("title") or "",
                        "author": row.get("author") or "",
                        "code": (row.get("metadata") or {}).get("sku") or "",
                        "current_source": row.get("cover_source"),
                    }
                )
                if len(picked) >= limit:
                    break
    return picked



async def measure(rows: list[dict]) -> dict:
    from app.services.cover_import.matching import InventoryBook
    from app.services.cover_import.sources import FallbackResolver

    async with httpx.AsyncClient(timeout=45) as client:
        resolver = FallbackResolver(client)
        results = []
        for row in rows:
            book = InventoryBook(
                title=row["title"], author=row["author"], isbn=row["isbn"]
            )
            outcome = await resolver.resolve(book, row["isbn"])
            chosen = outcome.chosen
            results.append(
                {
                    **row,
                    "decision": outcome.decision,
                    "source": chosen.source if chosen else "",
                    "product_title": chosen.title if chosen else "",
                    "product_publisher": chosen.publisher if chosen else "",
                    "product_isbn": chosen.product_isbn if chosen else "",
                    "has_image": bool(chosen and chosen.image_candidates),
                    "verdict": outcome.verdict.level if outcome.verdict else "",
                    "reasons": outcome.verdict.reasons if outcome.verdict else [],
                    "sources": outcome.tried(),
                }
            )
        return {"resolver_status": resolver.status(), "rows": results}


def summarise(payload: dict) -> None:
    rows = payload["rows"]
    total = len(rows)
    counts = Counter(r["decision"] or "no_source_usable" for r in rows)
    by_source = Counter(r["source"] or "-" for r in rows if r["decision"] == "verified")
    usable = sum(1 for r in rows if r["decision"] == "verified" and r["has_image"])
    print(f"\nresolver: {json.dumps(payload['resolver_status'])}")
    print(f"\nTried {total} unresolved ISBNs")
    for key in ("verified", "review", "no_source_usable"):
        n = counts.get(key, 0)
        print(f"  {key:16s} {n:3d}  ({(n / total * 100) if total else 0:5.1f}%)")
    print("  verified by source:", dict(by_source) or "none")
    reasons = Counter()
    for row in rows:
        for reason in row["reasons"]:
            reasons[reason.split("(")[0].strip()[:60]] += 1
    if reasons:
        print("  top review reasons:")
        for reason, n in reasons.most_common(6):
            print(f"    {n:3d}  {reason}")
    if total:
        print(
            "\nACTUAL SUCCESS RATE (verified ISBN + cover available): "
            f"{usable}/{total} = {usable / total * 100:.0f}%"
        )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--prefer", default="google", choices=list(_PREFER))
    parser.add_argument("--openlibrary", action="store_true")
    parser.add_argument("--write", default="")
    args = parser.parse_args()
    if args.openlibrary:
        os.environ["COVER_FALLBACK_OPENLIBRARY_ENABLED"] = "true"
    rows = asyncio.run(pick_isbns(args.limit, args.prefer))
    if not rows:
        print("No unresolved ISBNs found for that preference")
        return 1
    payload = asyncio.run(measure(rows))
    for row in payload["rows"]:
        sources = ", ".join(f"{s['source']}={s['state']}" for s in row["sources"])
        print(
            f"  {row['isbn']:14s} {(row['decision'] or 'none'):16s} "
            f"{(row['source'] or '-'):13s} {row['title'][:26]:28s} | {sources}"
        )
    summarise(payload)
    if args.write:
        Path(args.write).write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"\nwritten {args.write}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
