"""Diagnose one product page: what does it say about the book?

    cd backend
    .venv\\Scripts\\python.exe -m scripts.diagnose_link "<url>" [isbn]

Read-only. Prints the JSON-LD/OpenGraph ISBN, title, image candidates and the
ISBNs printed in the markup, so a link that failed verification can be explained
instead of guessed at.
"""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from scripts.validate_client_cover_links import HEADERS, fetch, parse_product_page


async def main(url: str, isbn: str = "") -> int:
    async with httpx.AsyncClient(timeout=40, headers=HEADERS) as client:
        res = await fetch(client, url)
    print(f"url        : {url}")
    print(f"final      : {res.final}")
    print(f"status     : {res.status}  {res.content_type}  {len(res.body)} bytes  image={res.is_image}")
    if not res.ok or res.is_image:
        return 1
    page = parse_product_page(res.text)
    print(f"ld/og ISBNs: {sorted(page['isbns'])}")
    print(f"page ISBNs : {sorted(page['page_isbns'])[:10]}")
    print(f"types      : {sorted(page['types'])}")
    print(f"titles     : {page['titles'][:4]}")
    print(f"authors    : {page['authors'][:4]}")
    print(f"publishers : {page['publishers'][:4]}")
    print(f"images     : {page['images'][:4]}")
    print(f"og:image   : {page['meta'].get('og:image')}")
    if isbn:
        hits = [m.start() for m in re.finditer(re.escape(isbn), res.text)]
        print(f"\nisbn {isbn} appears {len(hits)} time(s) in the markup")
        for pos in hits[:3]:
            print("   …", re.sub(r"\s+", " ", res.text[max(0, pos - 100):pos + 60]))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "")))
