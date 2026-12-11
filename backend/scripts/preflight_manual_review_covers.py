"""Pre-flight for the 43 manual-review rows (read-only).

Checks each of the 43 books against:
  * the Amazon-automation protection list (892 books);
  * the current live production cover (has it moved since the plan was built?);
  * the supplied WEB LINK's reachability and whether it is a direct image.

Nothing is written.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import Store
from scripts.validate_excel_web_link_covers import HEADERS, Pacer, fetch

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"


async def main() -> int:
    plan = json.loads((DOCS / ".excel-web-link-plan.json").read_text(encoding="utf-8"))
    protection = json.loads((DOCS / ".excel-web-link-protection.json").read_text(encoding="utf-8"))
    protected = set(protection.get("protected_book_ids") or [])
    rows = [r for r in plan["rows"] if r["status"] == "manual_review"]

    print(f"manual-review rows      : {len(rows)}")
    print(f"protected book ids      : {len(protected)}")
    overlap = [r for r in rows if r.get("book_id") in protected]
    print(f"rows ON the protected list: {len(overlap)}")
    for r in overlap:
        print(f"  PROTECTED {r['code']} {r['isbn']} {r['title'][:50]}")

    # is any of the 43 duplicated (two rows -> one book)?
    by_book: dict[str, list] = {}
    for r in rows:
        by_book.setdefault(r["book_id"], []).append(r)
    dupes = {k: v for k, v in by_book.items() if len(v) > 1}
    print(f"books addressed by >1 row : {len(dupes)}")
    for k, v in dupes.items():
        print(f"  {k} -> rows {[x['row'] for x in v]}")

    api_headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}
    pacer = Pacer(1.0)
    changed: list[str] = []
    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0), headers=HEADERS) as client:
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0), headers=api_headers) as api:
            store = Store(api)
            for r in rows:
                live = await store.get_live_cover(r["book_id"])
                if not live:
                    print(f"  MISSING {r['code']}: book id no longer exists")
                    continue
                if (live.get("cover_image_url") or "") != (r.get("previous_cover_url") or ""):
                    changed.append(r["code"])
                    print(
                        f"  COVER MOVED {r['code']:7s} plan={str(r.get('previous_cover_url'))[-38:]} "
                        f"live={str(live.get('cover_image_url'))[-38:]}"
                    )

    print(f"\nbooks whose cover changed since the plan: {len(changed)}")

    # Reachability of every supplied link (one paced attempt each, as the report did)
    print("\n--- link reachability (one attempt each) ---")
    reachable = blocked = not_image = 0
    details = []
    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0), headers=HEADERS) as client:
        for r in rows:
            got = await fetch(client, pacer, r["link"])
            kind = "image" if got.is_image else ("html" if got.ok else "blocked")
            if got.is_image:
                reachable += 1
            elif got.ok:
                not_image += 1
            else:
                blocked += 1
            details.append(
                {
                    "code": r["code"],
                    "row": r["row"],
                    "link": r["link"],
                    "http": got.status,
                    "content_type": got.content_type,
                    "kind": kind,
                    "bytes": len(got.body),
                }
            )
            print(f"  {r['code']:7s} {got.status:>3} {kind:8s} {got.content_type[:32]:32s} {len(got.body):>8}B")
    print(f"\ndirect image: {reachable}   html page: {not_image}   blocked/other: {blocked}")
    (DOCS / ".excel-web-link-manual-preflight.json").write_text(
        json.dumps(details, indent=1), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
