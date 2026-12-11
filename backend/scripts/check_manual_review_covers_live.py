"""Check the 39 applied covers render on the live website product pages.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.check_manual_review_covers_live

Read-only. Loads `https://www.alliedbook.com/shop/<slug>` for every applied book
and proves the page references the new `_client` object and no longer serves the
previous cover object.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import Store

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
STATE = DOCS / ".excel-web-link-manual-apply-state.json"
OUT = DOCS / ".excel-web-link-manual-live.json"
SITE = "https://www.alliedbook.com"


def main() -> int:
    state = json.loads(STATE.read_text(encoding="utf-8"))
    applied = state.get("applied") or {}

    import asyncio

    async def slugs() -> dict[str, str]:
        headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0"}
        async with httpx.AsyncClient(timeout=60, headers=headers) as api:
            store = Store(api)
            out: dict[str, str] = {}
            for code, entry in applied.items():
                row = await store.select_one(
                    "books", {"select": "id,slug", "id": f"eq.{entry['book_id']}"}
                )
                if row:
                    out[code] = row["slug"]
            return out

    slug_map = asyncio.run(slugs())
    results = []
    for code, entry in sorted(applied.items()):
        slug = slug_map.get(code)
        if not slug:
            results.append({"code": code, "verdict": "no slug in production"})
            continue
        url = f"{SITE}/shop/{slug}"
        new_name = entry["cover_url"].rsplit("/", 1)[-1]
        old_url = entry.get("previous") or ""
        old_name = old_url.rsplit("/", 1)[-1] if old_url else ""
        try:
            res = httpx.get(url, timeout=120, follow_redirects=True,
                            headers={"User-Agent": "AlliedBookCoAudit/1.0"})
        except httpx.HTTPError as exc:
            results.append({"code": code, "url": url, "verdict": str(exc)})
            continue
        body = res.text
        problems = []
        if res.status_code != 200:
            problems.append(f"HTTP {res.status_code}")
        if "temporary problem on our side" in body.lower():
            problems.append("error page")
        if new_name not in body and quote(entry["cover_url"], safe="") not in body:
            problems.append(f"new cover {new_name} not referenced")
        if old_name and old_name in body:
            problems.append(f"old cover {old_name} still referenced")
        results.append(
            {
                "code": code,
                "url": url,
                "http": res.status_code,
                "new_cover": new_name,
                "old_cover": old_name,
                "verdict": "verified" if not problems else "; ".join(problems),
            }
        )

    verified = sum(1 for r in results if r["verdict"] == "verified")
    OUT.write_text(
        json.dumps({"checked": len(results), "verified": verified, "results": results},
                   indent=1, ensure_ascii=False),
        encoding="utf-8",
    )
    for r in results:
        if r["verdict"] != "verified":
            print(f"  ! {r['code']:7s} {r['verdict']}")
    print(f"checked {len(results)}  verified {verified}  problems {len(results) - verified}")
    print(f"written: {OUT}")
    return 0 if verified == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
