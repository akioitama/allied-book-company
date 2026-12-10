"""Verify the four client-provided covers against live production.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.verify_four_client_covers

Read-only. For each of the four books it proves:

* `books.cover_image_url` equals the URL that was written and `cover_source`
  is `client-image`;
* that URL answers HTTP 200 with an image type and decodes;
* title / author / ISBN / SKU were not changed (only the three cover columns
  were written);
* no other book in `books` carries a `client-image` cover stamped by this run.

Writes `docs/.client-covers-fix-verification.json`.
"""

from __future__ import annotations

import asyncio
import io
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from PIL import Image

from app.services.cover_import.store import Store
from scripts.apply_four_client_covers import STATE, TARGETS

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / ".client-covers-fix-verification.json"

SELECT = (
    "id,slug,title,author,isbn,isbn13,publish_year,price_cents,stock,format,"
    "cover_image_url,cover_source,cover_checked_at,metadata"
)


def check_record(target: dict, row: dict, entry: dict) -> tuple[dict, list[str]]:
    """Compare one live row with what was written and what was there before."""
    meta = row.get("metadata") or {}
    record: dict[str, Any] = {
        "n": target["n"],
        "book_id": target["book_id"],
        "title": row.get("title"),
        "author": row.get("author"),
        "isbn": row.get("isbn"),
        "isbn13": row.get("isbn13"),
        "sku": meta.get("sku"),
        "slug": row.get("slug"),
        "price_cents": row.get("price_cents"),
        "stock": row.get("stock"),
        "cover_image_url": row.get("cover_image_url"),
        "cover_source": row.get("cover_source"),
        "cover_checked_at": row.get("cover_checked_at"),
        "expected_cover_url": entry.get("cover_url"),
        "previous_cover_url": entry.get("previous_cover_url"),
        "previous_cover_source": entry.get("previous_cover_source"),
    }
    problems: list[str] = []
    # 1) the record is still the same book
    if row.get("title") != target["title"]:
        problems.append(f"title changed to {row.get('title')!r}")
    if (row.get("author") or "") != target["author"]:
        problems.append(f"author changed to {row.get('author')!r}")
    if (row.get("isbn") or row.get("isbn13")) != target["isbn"]:
        problems.append(f"isbn changed to {row.get('isbn')!r}")
    if str(meta.get("sku") or "") != target["sku"]:
        problems.append(f"sku changed to {meta.get('sku')!r}")
    # 2) the cover columns are exactly what the apply step wrote
    if row.get("cover_image_url") != entry.get("cover_url"):
        problems.append("cover_image_url is not the uploaded URL")
    if row.get("cover_source") != "client-image":
        problems.append(f"cover_source is {row.get('cover_source')!r}")
    return record, problems


async def check_image(images: httpx.AsyncClient, record: dict, problems: list[str]) -> None:
    """The stored object must be publicly reachable and decode as an image."""
    res = await images.get(record.get("cover_image_url") or "")
    record["http"] = res.status_code
    record["content_type"] = res.headers.get("content-type")
    record["bytes"] = len(res.content)
    if res.status_code != 200 or not res.headers.get("content-type", "").startswith("image/"):
        problems.append(f"cover answered HTTP {res.status_code}")
        return
    try:
        with Image.open(io.BytesIO(res.content)) as img:
            record["size"] = f"{img.size[0]}x{img.size[1]}"
            record["format"] = img.format
    except Exception as exc:  # noqa: BLE001
        problems.append(f"image did not decode ({type(exc).__name__})")


async def main() -> int:
    state = json.loads(STATE.read_text(encoding="utf-8"))
    headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}
    results: list[dict[str, Any]] = []

    async with httpx.AsyncClient(timeout=90, headers=headers) as api:
        store = Store(api)
        async with httpx.AsyncClient(timeout=60, headers=headers) as images:
            for target in TARGETS:
                entry = state.get(str(target["n"])) or {}
                row = await store.select_one(
                    "books", {"select": SELECT, "id": f"eq.{target['book_id']}"}
                )
                if not row:
                    results.append(
                        {"n": target["n"], "book_id": target["book_id"], "verdict": "book missing"}
                    )
                    continue
                record, problems = check_record(target, row, entry)
                await check_image(images, record, problems)
                record["verdict"] = "verified" if not problems else "; ".join(problems)
                results.append(record)

        # 4) nothing outside the four was given a client-image cover by this run
        others = await store.select(
            "books",
            {
                "select": "id,title,cover_source,cover_checked_at",
                "cover_source": "eq.client-image",
                "cover_checked_at": "gte.2026-12-10T00:00:00Z",
                "limit": "200",
            },
        )
        target_ids = {t["book_id"] for t in TARGETS}
        unexpected = [b for b in others if b["id"] not in target_ids]

    verified = sum(1 for r in results if r["verdict"] == "verified")
    payload = {
        "checked": len(results),
        "verified": verified,
        "not_verified": len(results) - verified,
        "client_image_books_touched_today": len(others),
        "unexpected_books_touched": unexpected,
        "results": results,
    }
    OUT.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")

    for record in results:
        print(
            f"[{record.get('n')}] {record['verdict']:10s} {str(record.get('title'))[:52]:52s} "
            f"{record.get('cover_source')} {record.get('size')} {record.get('bytes')}B"
        )
    print(f"\nchecked {len(results)}  verified {verified}  problems {len(results) - verified}")
    print(
        f"books with a client-image cover stamped today: {len(others)} "
        f"(unexpected: {len(unexpected)})"
    )
    print(f"written: {OUT}")
    return 0 if verified == len(TARGETS) and not unexpected else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
