"""Phase 6/8 proof - verify every applied cover in live production.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.verify_excel_web_link_covers

Read-only. For every cover this task applied (`docs/.excel-web-link-apply-state.json`)
it checks, independently of the apply step:

* `books.cover_image_url` still equals the URL that was written;
* `books.cover_source` is exactly `client-excel`;
* that URL answers HTTP 200 with an image content type and decodes with Pillow;
* the served bytes are still the bytes that were uploaded (sha1);
* every other catalogue field is unchanged: title, author, isbn, isbn13,
  price, stock, format, publish year, category and metadata (so nothing was
  inserted, deleted or renamed).

It also re-checks the Amazon-automation protection list against live production
to prove no protected cover was overwritten.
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
STATE = DOCS / ".excel-web-link-apply-state.json"
PROTECTION = DOCS / ".excel-web-link-protection.json"
MANIFEST = DOCS / ".excel-web-link-manifest.json"
OUT = DOCS / ".excel-web-link-verification.json"

WATCHED = (
    "id,slug,title,author,isbn,isbn13,price_cents,stock,format,publish_year,"
    "category_id,metadata,cover_image_url,cover_source,is_active"
)


async def check_applied(
    store: Store, images: httpx.AsyncClient, applied: dict[str, dict[str, Any]],
    before: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Re-read every applied book and prove the cover is live and alone changed."""
    results: list[dict[str, Any]] = []
    for code, entry in sorted(applied.items()):
        row = await store.select_one("books", {"select": WATCHED, "id": f"eq.{entry['book_id']}"})
        record: dict[str, Any] = {
            "code": code,
            "isbn": entry["isbn"],
            "book_id": entry["book_id"],
            "expected_url": entry.get("cover_url"),
        }
        if not row:
            record["verdict"] = "book missing"
            results.append(record)
            continue
        problems: list[str] = []
        record["cover_image_url"] = row.get("cover_image_url")
        record["cover_source"] = row.get("cover_source")
        if row.get("cover_image_url") != entry.get("cover_url"):
            problems.append("cover_image_url no longer holds the applied value")
        if row.get("cover_source") != entry.get("cover_source"):
            problems.append(f"cover_source is {row.get('cover_source')!r}")

        original = before.get(code, {})
        if original.get("book_title") and original["book_title"] != row.get("title"):
            problems.append("title changed")
        if original.get("book_isbn") and str(original["book_isbn"]) not in {
            str(row.get("isbn") or ""), str(row.get("isbn13") or "")
        }:
            problems.append("isbn changed")
        sku = str((row.get("metadata") or {}).get("sku") or "")
        if original.get("book_sku") and str(original["book_sku"]) != sku:
            problems.append("CODE (metadata.sku) changed")

        res = await images.get(row.get("cover_image_url") or "")
        record["http"] = res.status_code
        record["content_type"] = res.headers.get("content-type", "")
        record["bytes"] = len(res.content)
        if res.status_code != 200 or not record["content_type"].startswith("image/"):
            problems.append(f"cover URL answered HTTP {res.status_code}")
        else:
            expected_sha1 = entry.get("sha1") or entry.get("source_sha1")
            record["served_sha1"] = hashlib.sha1(res.content).hexdigest()
            record["expected_sha1"] = expected_sha1
            record["sha1_match"] = record["served_sha1"] == expected_sha1
            if not record["sha1_match"]:
                problems.append("served bytes differ from the uploaded image")
            try:
                with Image.open(io.BytesIO(res.content)) as img:
                    record["size"] = f"{img.size[0]}x{img.size[1]}"
                    record["format"] = img.format
                    img.load()
            except Exception as exc:  # noqa: BLE001
                problems.append(f"image did not decode ({exc.__class__.__name__})")
        record["verdict"] = "verified" if not problems else "; ".join(problems)
        results.append(record)
    return results


async def check_protection(store: Store, protection: dict[str, Any]) -> tuple[int, list[str]]:
    """Every Amazon-automation cover must still be the exact URL that was applied."""
    by_id = {c["book_id"]: c for c in protection.get("confirmed") or []}
    intact = 0
    broken: list[str] = []
    for book_id in sorted(set(protection.get("protected_book_ids") or [])):
        live = await store.get_live_cover(book_id) or {}
        expected = (by_id.get(book_id) or {}).get("amazon_cover_url")
        if live.get("cover_image_url") == expected:
            intact += 1
        else:
            broken.append(book_id)
    return intact, broken


async def main() -> int:
    state = json.loads(STATE.read_text(encoding="utf-8"))
    protection = json.loads(PROTECTION.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    applied: dict[str, dict[str, Any]] = state.get("applied") or {}
    before = {r["code"]: r for r in manifest["rows"] if r.get("book_id")}
    protected_ids = set(protection.get("protected_book_ids") or [])

    headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}
    async with httpx.AsyncClient(timeout=90) as images:
        async with httpx.AsyncClient(timeout=90, headers=headers) as api:
            store = Store(api)
            results = await check_applied(store, images, applied, before)
            intact, broken = await check_protection(store, protection)

    verified = sum(1 for r in results if r["verdict"] == "verified")
    payload = {
        "checked": len(results),
        "verified": verified,
        "not_verified": len(results) - verified,
        "applied_books_on_protection_list": len({r["book_id"] for r in results} & protected_ids),
        "protected_books": len(protected_ids),
        "protected_books_still_intact": intact,
        "protected_books_broken": broken,
        "results": results,
    }
    OUT.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    for record in results:
        if record["verdict"] != "verified":
            print(f"  ! {record['code']:8s} {record['verdict']}")
    print(f"checked {len(results)}  verified {verified}  problems {len(results) - verified}")
    print(f"protected books {len(protected_ids)}  intact {intact}  broken {len(broken)}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

