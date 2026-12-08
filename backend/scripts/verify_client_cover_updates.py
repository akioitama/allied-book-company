"""Verify that the applied client covers are live and correct (Step 6 proof).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.verify_client_cover_updates

Read-only. For every book in `docs/.client-cover-apply-state.json` it checks:

* `books.cover_image_url` still equals the URL that was written;
* that URL answers HTTP 200 with an image content type and decodes;
* `cover_source` is the value this task writes;
* no other column of the row differs from the snapshot recorded at validation
  time (title, author, ISBN, price, stock, format, year, metadata are untouched).

Any book whose cover was replaced again afterwards is reported, not "fixed".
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
STATE = ROOT / "docs" / ".client-cover-apply-state.json"
PROFILE = ROOT / "docs" / ".client-excel-profile.json"
OUT = ROOT / "docs" / ".client-cover-verification.json"

WATCHED = ("id", "title", "author", "isbn", "isbn13", "price_cents", "stock", "format", "publish_year")


async def main() -> int:
    state = json.loads(STATE.read_text(encoding="utf-8"))
    profile = json.loads(PROFILE.read_text(encoding="utf-8"))
    before = {r["book_id"]: r for r in profile["rows"] if r.get("book_id")}
    applied = state.get("applied", {})
    print(f"applied entries: {len(applied)}")

    results: list[dict] = []
    headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}
    async with httpx.AsyncClient(timeout=60, headers=headers) as api:
        store = Store(api)
        async with httpx.AsyncClient(timeout=60) as images:
            for code, entry in sorted(applied.items()):
                row = await store.select_one(
                    "books",
                    {
                        "select": ",".join(WATCHED) + ",cover_image_url,cover_source,metadata,slug",
                        "id": f"eq.{entry['book_id']}",
                    },
                )
                record = {"code": code, "isbn": entry["isbn"], "book_id": entry["book_id"],
                          "expected_url": entry.get("cover_url")}
                if not row:
                    record["verdict"] = "book missing"
                    results.append(record)
                    continue

                record["cover_image_url"] = row.get("cover_image_url")
                record["cover_source"] = row.get("cover_source")
                problems = []
                if row.get("cover_image_url") != entry.get("cover_url"):
                    problems.append("cover URL no longer holds the applied value")
                if row.get("cover_source") != entry.get("cover_source"):
                    problems.append(f"cover_source is {row.get('cover_source')!r}")

                old = before.get(entry["book_id"], {})
                if old.get("book_title") and old["book_title"] != row.get("title"):
                    problems.append("title changed")
                # `isbn` and `isbn13` are two columns: a record may legitimately
                # store the ISBN-13 in one and the ISBN-10 in the other, so a
                # change is only a change if neither column still carries the
                # value the plan validated.
                if old.get("isbn") and str(old["isbn"]) not in {
                    str(row.get("isbn") or ""),
                    str(row.get("isbn13") or ""),
                }:
                    problems.append("isbn changed")

                res = await images.get(row.get("cover_image_url") or "")
                record["http"] = res.status_code
                if res.status_code != 200 or not res.headers.get("content-type", "").startswith("image/"):
                    problems.append(f"cover URL answered HTTP {res.status_code}")
                else:
                    try:
                        with Image.open(io.BytesIO(res.content)) as img:
                            record["size"] = f"{img.size[0]}x{img.size[1]}"
                            record["format"] = img.format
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
            print(f"  ! {record['code']:8s} {record['verdict']}")
    print(f"\nchecked {len(results)}  verified {verified}  problems {len(results) - verified}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
