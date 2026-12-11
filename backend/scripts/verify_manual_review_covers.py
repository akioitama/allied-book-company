"""Independent live verification of the manual-review cover updates.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.verify_manual_review_covers

Read-only. For every applied book it re-reads production and proves:
  * `cover_image_url` still equals the URL that was written;
  * `cover_source = 'client-excel'`;
  * the URL answers HTTP 200, is an image, decodes, and the bytes equal the
    bytes that were uploaded;
  * the record is still the same book (title / ISBN unchanged).

It then re-checks every Amazon-automation protected book and confirms none of
their covers was modified.

Writes `docs/.excel-web-link-manual-verification.json`.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from PIL import Image

from app.services.cover_import.store import Store

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
STATE = DOCS / ".excel-web-link-manual-apply-state.json"
PROTECTION = DOCS / ".excel-web-link-protection.json"
OUT = DOCS / ".excel-web-link-manual-verification.json"

SELECT = (
    "id,slug,title,author,isbn,isbn13,price_cents,stock,"
    "cover_image_url,cover_source,cover_checked_at,metadata"
)


async def check_applied(
    store: Store, api: httpx.AsyncClient, code: str, entry: dict, protected: set[str]
) -> dict[str, Any]:
    row = await store.select_one("books", {"select": SELECT, "id": f"eq.{entry['book_id']}"})
    rec: dict[str, Any] = {
        "code": code,
        "book_id": entry["book_id"],
        "title_expected": entry["title"],
        "expected_url": entry["cover_url"],
    }
    problems: list[str] = []
    if not row:
        rec["verdict"] = "book missing"
        return rec
    meta = row.get("metadata") or {}
    rec.update(
        title=row.get("title"),
        author=row.get("author"),
        isbn=row.get("isbn"),
        sku=meta.get("sku"),
        cover_image_url=row.get("cover_image_url"),
        cover_source=row.get("cover_source"),
        price_cents=row.get("price_cents"),
        stock=row.get("stock"),
    )
    if row.get("title") != entry["title"]:
        problems.append("title changed")
    if (row.get("isbn") or row.get("isbn13")) != entry["isbn"]:
        problems.append("isbn changed")
    if row.get("cover_image_url") != entry["cover_url"]:
        problems.append("cover_image_url is not the written URL")
    if row.get("cover_source") != "client-excel":
        problems.append(f"cover_source is {row.get('cover_source')!r}")
    if entry["book_id"] in protected:
        problems.append("AMAZON-PROTECTED BOOK WAS MODIFIED")

    res = await api.get(row.get("cover_image_url") or "")
    rec["http"] = res.status_code
    rec["content_type"] = res.headers.get("content-type")
    rec["bytes"] = len(res.content)
    rec["sha1"] = hashlib.sha1(res.content).hexdigest()
    if res.status_code != 200 or not res.headers.get("content-type", "").startswith("image/"):
        problems.append(f"cover answered HTTP {res.status_code}")
    else:
        try:
            with Image.open(io.BytesIO(res.content)) as img:
                rec["size"] = f"{img.size[0]}x{img.size[1]}"
                rec["format"] = img.format
        except Exception as exc:  # noqa: BLE001
            problems.append(f"image did not decode ({type(exc).__name__})")
    if entry.get("sha1") and rec["sha1"] != entry["sha1"]:
        problems.append("served bytes differ from the upload")
    rec["verdict"] = "verified" if not problems else "; ".join(problems)
    return rec


async def main() -> int:
    state = json.loads(STATE.read_text(encoding="utf-8"))
    protection = json.loads(PROTECTION.read_text(encoding="utf-8"))
    protected = set(protection.get("protected_book_ids") or [])
    applied = state.get("applied") or {}
    same = state.get("same_cover") or {}

    headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}
    results: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=90, headers=headers) as api:
        store = Store(api)
        for code, entry in sorted(applied.items()):
            results.append(await check_applied(store, api, code, entry, protected))

        # Re-check every cover the Amazon automation owns, from live production.
        expected: dict[str, str] = {}
        for item in protection.get("confirmed") or []:
            book_id = item.get("book_id")
            url = item.get("live_cover_url") or item.get("amazon_cover_url")
            if book_id and url:
                expected.setdefault(book_id, url)
        broken: list[dict[str, str]] = []
        for book_id, url in expected.items():
            live = await store.get_live_cover(book_id)
            if not live or (live.get("cover_image_url") or "") != url:
                broken.append({"book_id": book_id, "expected": url})

    verified = sum(1 for r in results if r["verdict"] == "verified")
    payload = {
        "applied_checked": len(results),
        "applied_verified": verified,
        "applied_failed": len(results) - verified,
        "same_cover": len(same),
        "protected_books": len(protected),
        "protected_covers_checked": len(expected),
        "protected_covers_broken": broken,
        "results": results,
    }
    OUT.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")

    for r in results:
        if r["verdict"] != "verified":
            print(f"  ! {r['code']:7s} {r['verdict']}")
    print(f"applied checked {len(results)}  verified {verified}  problems {len(results) - verified}")
    print(f"same-cover rows {len(same)}")
    print(f"protected covers re-checked {len(expected)}  broken {len(broken)}")
    print(f"written: {OUT}")
    return 0 if verified == len(results) and not broken else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
