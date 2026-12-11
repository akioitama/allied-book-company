"""Read-only diagnostics for the Excel WEB LINK cover update (Phases 3-5).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.debug_excel_web_link_links --only F0571,E7017
    .venv\\Scripts\\python.exe -m scripts.debug_excel_web_link_links --host vanguardbooks.com

Prints, for each requested row, the exact URL visited, its HTTP status, content
type and size, the first bytes of the body, and the image candidates the parser
extracted - so a rejection can be explained precisely instead of guessed at.
Nothing is uploaded and `books` is never written.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from scripts.validate_excel_web_link_covers import (
    HEADERS,
    MANIFEST,
    Pacer,
    blocked_reason,
    candidate_urls,
    fetch,
    parse_page,
)

ROOT = Path(__file__).resolve().parents[2]


async def main(args: argparse.Namespace) -> int:
    rows = json.loads(MANIFEST.read_text(encoding="utf-8"))["rows"]
    wanted = {c.strip().upper() for c in (args.only or "").split(",") if c.strip()}
    picked = [
        r for r in rows
        if (r["code"] in wanted if wanted else True)
        and (args.host in r["link_host"] if args.host else True)
    ][: args.limit or len(rows)]
    pacer = Pacer(args.delay)
    async with httpx.AsyncClient(timeout=httpx.Timeout(45.0, connect=10.0), headers=HEADERS) as client:
        for row in picked:
            print("=" * 100)
            print(f"row {row['row']}  {row['code']}  isbn={row['isbn']}")
            print(f"link: {row['link']}")
            first = await fetch(client, pacer, row["link"])
            print(f"  -> HTTP {first.status} {first.content_type} {len(first.body)} bytes  final={first.final}")
            if not first.ok:
                print("  blocked:", blocked_reason(first))
                continue
            if first.is_image:
                print("  first bytes:", first.body[:16])
                continue
            page = parse_page(first.text, first.final)
            print(f"  jsonld isbns={page['isbns']} page_isbns={page['page_isbns']}")
            print(f"  titles={[t[:70] for t in page['titles'][:3]]}")
            print(f"  authors={page['authors'][:3]}")
            for group, items in page["images"].items():
                print(f"  {group} ({len(items)}): {[i[:110] for i in items[:5]]}")
            for group, url in candidate_urls(page, first.final)[:6]:
                image = await fetch(client, pacer, url, referer=first.final)
                print(f"  [{group}] HTTP {image.status} {image.content_type} {len(image.body)}b {url[:120]}")
                if image.ok and image.is_image:
                    print(f"      first bytes: {image.body[:12]}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", default="")
    parser.add_argument("--host", default="")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--delay", type=float, default=4.0)
    raise SystemExit(asyncio.run(main(parser.parse_args())))
