"""Re-confirm the 73 listed books against live production and storage (read-only).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.recheck_73_updated_books

For every book in `docs/.client-image-73-updated-books.json` this re-reads the live
row (cover source + URL) and downloads the cover, checking HTTP 200 and that the
image decodes. Prints a pass/fail count; writes nothing except a JSON snapshot.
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
LIST = DOCS / ".client-image-73-updated-books.json"
OUT = DOCS / ".client-image-73-recheck.json"


async def main() -> int:
    books = json.loads(LIST.read_text(encoding="utf-8"))["books"]
    headers = {"User-Agent": "AlliedBookCoCoverAudit/1.0 (read-only)"}
    results: list[dict] = []
    async with httpx.AsyncClient(timeout=90, headers=headers) as api:
        store = Store(api)
        async with httpx.AsyncClient(timeout=60) as images:
            for row in books:
                live = await store.select_one(
                    "books", {"select": "id,cover_image_url,cover_source", "id": f"eq.{row['book_id']}"}
                )
                problems = []
                if not live:
                    problems.append("book missing")
                else:
                    if live.get("cover_source") != "client-image":
                        problems.append("cover_source changed")
                    if live.get("cover_image_url") != row["cover_url"]:
                        problems.append("cover URL changed")
                res = await images.get(row["cover_url"])
                size = ""
                if res.status_code != 200 or not res.headers.get("content-type", "").startswith("image/"):
                    problems.append(f"HTTP {res.status_code}")
                else:
                    try:
                        with Image.open(io.BytesIO(res.content)) as img:
                            size = f"{img.size[0]}x{img.size[1]}"
                    except Exception:  # noqa: BLE001
                        problems.append("image did not decode")
                results.append({
                    "book_id": row["book_id"], "code": row["code"], "title": row["title"],
                    "size": size, "bytes": len(res.content),
                    "ok": not problems, "problems": problems,
                })

    ok = sum(1 for r in results if r["ok"])
    OUT.write_text(json.dumps({"checked": len(results), "ok": ok, "results": results},
                              indent=1, ensure_ascii=False), encoding="utf-8")
    for r in results:
        if not r["ok"]:
            print("  !", r["code"], r["book_id"][:8], r["problems"])
    print(f"checked {len(results)}  ok {ok}  problems {len(results) - ok}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
