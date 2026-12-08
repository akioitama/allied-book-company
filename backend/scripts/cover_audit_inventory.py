"""Read-only inventory of the production catalogue's cover columns.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.cover_audit_inventory

Selects every `books` row (id, cover URL, source, ISBN, title) and reports the
shape of the catalogue: how many books, how many distinct cover URLs, which
hosts they live on and how the sources split. Used to size the full audit
before it runs. Writes `docs/.cover-audit-inventory.json` and touches nothing.
"""

from __future__ import annotations

import asyncio
import collections
import json
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import Store

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / ".cover-audit-inventory.json"

COLUMNS = "id,title,author,isbn,isbn13,cover_image_url,cover_source,cover_checked_at,metadata"


async def fetch_all(store: Store) -> list[dict]:
    rows: list[dict] = []
    offset = 0
    while True:
        page = await store.select(
            "books", {"select": COLUMNS, "order": "id", "limit": "1000", "offset": str(offset)}
        )
        rows.extend(page)
        if len(page) < 1000:
            break
        offset += len(page)
    return rows


async def main() -> int:
    headers = {"User-Agent": "AlliedBookCoCoverAudit/1.0 (read-only audit)"}
    async with httpx.AsyncClient(timeout=120, headers=headers) as client:
        rows = await fetch_all(Store(client))

    urls = [r["cover_image_url"] for r in rows if r.get("cover_image_url")]
    hosts = collections.Counter(urllib.parse.urlsplit(u).netloc for u in urls)
    schemes = collections.Counter(urllib.parse.urlsplit(u).scheme or "(none)" for u in urls)
    payload = {
        "total_books": len(rows),
        "unique_book_ids": len({r["id"] for r in rows}),
        "books_without_url": sum(1 for r in rows if not r.get("cover_image_url")),
        "books_with_url": len(urls),
        "distinct_cover_urls": len(set(urls)),
        "url_schemes": dict(schemes),
        "hosts": dict(hosts.most_common()),
        "by_source": dict(
            collections.Counter(r.get("cover_source") or "(null)" for r in rows).most_common()
        ),
        "ids": [r["id"] for r in rows],
    }
    OUT.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"total books          : {payload['total_books']}")
    print(f"unique book ids      : {payload['unique_book_ids']}")
    print(f"books with a URL     : {payload['books_with_url']}")
    print(f"  distinct URLs      : {payload['distinct_cover_urls']}")
    print(f"books without a URL  : {payload['books_without_url']}")
    print(f"URL schemes          : {payload['url_schemes']}")
    print("by cover_source      :")
    for name, count in payload["by_source"].items():
        print(f"  {count:6d}  {name}")
    print("top hosts            :")
    for host, count in list(payload["hosts"].items())[:15]:
        print(f"  {count:6d}  {host}")
    print(f"\nwritten: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
