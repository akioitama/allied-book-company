"""Verify the approved manual-review covers against live production.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.verify_approved_review_covers

Read-only. For every book in `docs/.client-image-review-apply-state.json` it
proves the URL still holds the uploaded file, that the file answers HTTP 200 with
an image type and decodes, that `cover_source` is `client-image`, that the title
is unchanged, and that the book is not on the Amazon protection list.

Writes `docs/.client-image-review-verification.json`.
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
STATE = ROOT / "docs" / ".client-image-review-apply-state.json"
EXCLUSIONS = ROOT / "docs" / ".amazon-cover-exclusions.json"
OUT = ROOT / "docs" / ".client-image-review-verification.json"


async def main() -> int:
    state = json.loads(STATE.read_text(encoding="utf-8"))
    applied = state.get("applied", {})
    excluded: set[str] = set()
    if EXCLUSIONS.exists():
        excluded = {
            c["book_id"]
            for c in json.loads(EXCLUSIONS.read_text(encoding="utf-8")).get("confirmed", [])
            if c.get("book_id")
        }

    results: list[dict] = []
    headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}
    async with httpx.AsyncClient(timeout=90, headers=headers) as api:
        store = Store(api)
        async with httpx.AsyncClient(timeout=60) as images:
            for name, entry in sorted(applied.items()):
                row = await store.select_one(
                    "books",
                    {"select": "id,title,isbn,isbn13,cover_image_url,cover_source",
                     "id": f"eq.{entry['book_id']}"},
                )
                record = {
                    "file": name,
                    "book_id": entry["book_id"],
                    "code": entry.get("code"),
                    "isbn": entry.get("isbn"),
                    "title": entry.get("title"),
                    "expected_url": entry.get("cover_url"),
                }
                problems: list[str] = []
                if not row:
                    record["verdict"] = "book missing"
                    results.append(record)
                    continue
                if entry["book_id"] in excluded:
                    problems.append("AMAZON-PROTECTED BOOK WAS MODIFIED")
                if row.get("cover_image_url") != entry.get("cover_url"):
                    problems.append("cover URL no longer holds the applied file")
                if row.get("cover_source") != "client-image":
                    problems.append(f"cover_source is {row.get('cover_source')!r}")
                if entry.get("title") and row.get("title") != entry["title"]:
                    problems.append("title changed")

                res = await images.get(row.get("cover_image_url") or "")
                record["http"] = res.status_code
                record["cover_url"] = row.get("cover_image_url")
                if res.status_code != 200 or not res.headers.get("content-type", "").startswith("image/"):
                    problems.append(f"cover answered HTTP {res.status_code}")
                else:
                    try:
                        with Image.open(io.BytesIO(res.content)) as img:
                            record["size"] = f"{img.size[0]}x{img.size[1]}"
                    except Exception as exc:  # noqa: BLE001
                        problems.append(f"image did not decode ({exc.__class__.__name__})")
                record["bytes"] = len(res.content)
                record["verdict"] = "verified" if not problems else "; ".join(problems)
                results.append(record)

    verified = sum(1 for r in results if r["verdict"] == "verified")
    payload = {
        "checked": len(results),
        "verified": verified,
        "not_verified": len(results) - verified,
        "results": results,
    }
    OUT.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    for record in results:
        if record["verdict"] != "verified":
            print(f"  ! {record['file'][-22:]} {record['verdict']}")
    print(f"checked {len(results)}  verified {verified}  problems {len(results) - verified}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
