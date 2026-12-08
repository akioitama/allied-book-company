"""Read-only live check: do all 82 applied client-image covers still serve? 

    cd backend
    .venv\\Scripts\\python.exe -m scripts.check_all_client_covers_live
"""

from __future__ import annotations

import asyncio
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from PIL import Image

from app.services.cover_import.store import Store

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
OUT = DOCS / ".client-98-live-check.json"


async def main() -> int:
    recon = json.loads((DOCS / ".client-98-reconciliation.json").read_text(encoding="utf-8"))
    handled = {r["file"] for r in recon["photos"] if r["applied_book_id"]}

    sem = asyncio.Semaphore(12)
    results: list[dict] = []
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0),
                                 headers={"User-Agent": "AlliedBookCoCoverAudit/1.0"}) as c:
        store = Store(c)

        async def check(book_id: str) -> None:
            async with sem:
                row = await store.select_one(
                    "books", {"select": "id,title,isbn,isbn13,cover_image_url,cover_source",
                              "id": f"eq.{book_id}"})
                if not row:
                    results.append({"book_id": book_id, "ok": False, "reason": "book missing"})
                    return
                url = row.get("cover_image_url") or ""
                rec = {"book_id": book_id, "title": row.get("title"),
                       "isbn": row.get("isbn13") or row.get("isbn"),
                       "cover_source": row.get("cover_source"), "url": url}
                if not url:
                    rec.update(ok=False, reason="no cover URL")
                else:
                    try:
                        res = await c.get(url)
                        rec["http"] = res.status_code
                        if res.status_code != 200 or not res.headers.get("content-type", "").startswith("image/"):
                            rec.update(ok=False, reason=f"HTTP {res.status_code}")
                        else:
                            with Image.open(io.BytesIO(res.content)) as img:
                                img.load()
                                rec["size"] = f"{img.size[0]}x{img.size[1]}"
                            rec["ok"] = row.get("cover_source") == "client-image"
                            if not rec["ok"]:
                                rec["reason"] = f"source={row.get('cover_source')}"
                    except Exception as exc:  # noqa: BLE001
                        rec.update(ok=False, reason=f"decode {exc.__class__.__name__}")
                results.append(rec)

        await asyncio.gather(*[check(b) for b in sorted(recon["by_book"])])

    ok = sum(1 for r in results if r.get("ok"))
    OUT.write_text(json.dumps({"checked": len(results), "ok": ok, "results": results},
                              indent=1, ensure_ascii=False), encoding="utf-8")
    for r in results:
        if not r.get("ok"):
            print(f"  ! {r['book_id'][:8]} {str(r.get('title'))[:44]} -> {r.get('reason')}")
    print(f"books checked {len(results)}  live+client-image {ok}  problems {len(results) - ok}")
    print(f"photographs applied: {len(handled)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
