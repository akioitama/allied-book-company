"""Apply the validated manual-review covers (Phase 2 of the Excel WEB LINK task).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.apply_manual_review_covers            # dry run
    .venv\\Scripts\\python.exe -m scripts.apply_manual_review_covers --apply    # upload + write

Reads `docs/.excel-web-link-manual-prevalidation.json` (produced by
`prevalidate_manual_review_covers`) and writes ONLY the rows it marked `valid`.

Per row, the same six steps as `apply_excel_web_link_covers.py`:

  1. refuse a book on the Amazon-automation protection list;
  2. refuse if the live cover moved since the plan was built;
  3. skip if production already serves this exact image (sha1 identical);
  4. re-download the artwork from the *same* URL recorded in the plan and
     re-validate it, so a source that changed is never uploaded;
  5. upload to the existing `book-covers` bucket as `{CODE}_{ISBN}_client`,
     read the object back and compare its bytes;
  6. write only `cover_image_url`, `cover_source` (`client-excel`) and
     `cover_checked_at`, conditionally on the cover being unchanged.

State goes to `docs/.excel-web-link-manual-apply-state.json`.
"""

from __future__ import annotations

import argparse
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

from app.services.cover_import.images import ImageRejected, validate_cover
from app.services.cover_import.store import Store
from app.services.cover_pipeline import (
    CoverHit,
    ensure_bucket,
    storage_object_exists,
    upload_cover_object,
)
from scripts.validate_excel_web_link_covers import HEADERS, Pacer, fetch

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
PREVALIDATION = DOCS / ".excel-web-link-manual-prevalidation.json"
PROTECTION = DOCS / ".excel-web-link-protection.json"
STATE = DOCS / ".excel-web-link-manual-apply-state.json"

COVER_SOURCE = "client-excel"


def load_state() -> dict[str, Any]:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {}


def save_state(state: dict[str, Any]) -> None:
    STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")


def same_pixels(first: bytes, second: bytes) -> bool:
    try:
        with Image.open(io.BytesIO(first)) as a, Image.open(io.BytesIO(second)) as b:
            if a.size != b.size:
                return False
            return a.convert("RGB").tobytes() == b.convert("RGB").tobytes()
    except Exception:  # noqa: BLE001
        return False


async def same_image_as_live(images: httpx.AsyncClient, url: str, sha1: str) -> bool:
    """True when the live cover already is this exact image."""
    if not url:
        return False
    try:
        res = await images.get(url, timeout=60)
    except httpx.HTTPError:
        return False
    if res.status_code != 200 or not res.headers.get("content-type", "").startswith("image/"):
        return False
    return hashlib.sha1(res.content).hexdigest() == sha1


async def apply_one(
    store: Store,
    client: httpx.AsyncClient,
    images: httpx.AsyncClient,
    pacer: Pacer,
    record: dict[str, Any],
    protected: set[str],
) -> dict[str, Any]:
    """Download -> validate -> upload -> read back -> conditional write -> verify."""
    book_id = record["book_id"]
    if book_id in protected:
        return {"result": "refused", "reason": "book's cover was applied by the Amazon automation"}

    live = await store.get_live_cover(book_id)
    if not live:
        return {"result": "failed", "reason": "the book no longer exists"}
    if (live.get("cover_image_url") or "") != (record.get("previous_cover_url") or ""):
        return {
            "result": "skipped",
            "reason": "the book's cover changed since validation - left untouched",
            "live_cover_url": live.get("cover_image_url"),
        }
    if await same_image_as_live(images, live.get("cover_image_url") or "", record["image_sha1"]):
        return {
            "result": "same_cover",
            "reason": "production already serves this exact image (sha1 identical)",
            "live_cover_url": live.get("cover_image_url"),
        }

    image = await fetch(client, pacer, record["image_url"])
    if not image.body:
        return {"result": "failed", "reason": f"artwork re-download failed (HTTP {image.status})"}
    if hashlib.sha1(image.body).hexdigest() != record["image_sha1"]:
        try:
            with Image.open(io.BytesIO(image.body)) as decoded:
                changed = decoded.size != (record["image_width"], record["image_height"])
        except Exception:  # noqa: BLE001
            changed = True
        if changed:
            return {"result": "failed", "reason": "the artwork changed at the source since validation"}
    try:
        validated = validate_cover(image.body, record["image_url"])
    except ImageRejected as exc:
        return {"result": "failed", "reason": f"artwork failed re-validation: {exc}"}

    await ensure_bucket(client)
    url = await upload_cover_object(
        client, record["object_key"], CoverHit(image.body, validated.content_type, COVER_SOURCE)
    )
    if not url:
        return {"result": "failed", "reason": "the image could not be stored in book-covers"}

    try:
        stored = await images.get(url, timeout=60)
    except httpx.HTTPError as exc:
        return {"result": "failed", "reason": f"the stored object could not be read back ({exc})"}
    if stored.status_code != 200 or not stored.headers.get("content-type", "").startswith("image/"):
        return {
            "result": "failed",
            "reason": f"the stored object could not be read back (HTTP {stored.status_code})",
        }
    if hashlib.sha1(stored.content).hexdigest() != hashlib.sha1(image.body).hexdigest():
        if not same_pixels(stored.content, image.body):
            return {"result": "failed", "reason": "the stored object's bytes differ from the upload"}
    if not await storage_object_exists(client, url):
        return {"result": "failed", "reason": "the stored object did not answer HEAD 200"}

    written = await store.update_cover_if_unchanged(
        book_id,
        url=url,
        source=COVER_SOURCE,
        expected_cover_url=record.get("previous_cover_url"),
    )
    if not written:
        return {"result": "skipped", "reason": "the cover changed at write time - left untouched"}

    check = await store.get_live_cover(book_id) or {}
    if check.get("cover_image_url") != url:
        return {"result": "failed", "reason": "the database write did not stick"}
    if check.get("cover_source") != COVER_SOURCE:
        return {"result": "failed", "reason": "cover_source did not stick"}
    try:
        verified = await images.get(url, timeout=60)
        with Image.open(io.BytesIO(verified.content)) as decoded:
            size = f"{decoded.size[0]}x{decoded.size[1]}"
    except Exception as exc:  # noqa: BLE001
        return {"result": "failed", "reason": f"the production image did not decode ({exc})"}

    return {
        "result": "applied",
        "cover_url": url,
        "cover_source": COVER_SOURCE,
        "width": validated.width,
        "height": validated.height,
        "bytes": validated.bytes,
        "previous": record.get("previous_cover_url"),
        "previous_source": record.get("previous_cover_source"),
        "verified_http": verified.status_code,
        "verified_size": size,
        "sha1": hashlib.sha1(verified.content).hexdigest(),
    }


async def main(args: argparse.Namespace) -> int:
    pre = json.loads(PREVALIDATION.read_text(encoding="utf-8"))
    protection = json.loads(PROTECTION.read_text(encoding="utf-8"))
    protected = set(protection.get("protected_book_ids") or [])

    valid = [r for r in pre["rows"] if r.get("status") == "valid"]
    rejected = [r for r in pre["rows"] if r.get("status") != "valid"]

    state = load_state()
    applied_codes = set(state.get("applied") or {})
    todo = [r for r in valid if r["code"] not in applied_codes]
    if args.only:
        wanted = {c.strip().upper() for c in args.only.split(",") if c.strip()}
        todo = [r for r in todo if r["code"].upper() in wanted]
    if args.limit:
        todo = todo[: args.limit]

    print(f"pre-validated rows : {len(pre['rows'])}  {pre['status_counts']}")
    print(f"valid to apply     : {len(valid)}")
    print(f"rejected (skipped) : {len(rejected)}  {[r['code'] for r in rejected]}")
    print(f"this run           : {len(todo)}   already applied: {len(applied_codes)}")

    stats: dict[str, int] = {}
    pacer = Pacer(args.delay)
    api_headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(60.0, connect=10.0), headers=HEADERS
    ) as client:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(60.0, connect=10.0), headers=api_headers
        ) as api:
            store = Store(api)
            for index, record in enumerate(todo, 1):
                if not args.apply:
                    print(
                        f"  [dry] {record['code']:7s} {record['isbn']:14s} "
                        f"{record['image_width']}x{record['image_height']:<5} "
                        f"{str(record['title'])[:52]}"
                    )
                    continue
                try:
                    outcome = await apply_one(store, client, client, pacer, record, protected)
                except Exception as exc:  # noqa: BLE001 - one row must not stop the run
                    outcome = {"result": "failed", "reason": f"{type(exc).__name__}: {exc}"}
                bucket = outcome["result"]
                stats[bucket] = stats.get(bucket, 0) + 1
                entry = {
                    "row": record["row"],
                    "code": record["code"],
                    "isbn": record["isbn"],
                    "book_id": record["book_id"],
                    "title": record["title"],
                    "link": record["link"],
                    "image_url": record["image_url"],
                    "object_key": record["object_key"],
                    **outcome,
                }
                target = {
                    "applied": "applied",
                    "same_cover": "same_cover",
                    "skipped": "skipped",
                }.get(bucket, "failed")
                state.setdefault(target, {})[record["code"]] = entry
                save_state(state)
                print(
                    f"  [{index}/{len(todo)}] {record['code']:7s} {bucket:10s} "
                    f"{str(outcome.get('reason') or outcome.get('cover_url'))[:70]}",
                    flush=True,
                )
                await asyncio.sleep(args.delay)

    if args.apply:
        print("\n--- result ---")
        for key, value in sorted(stats.items()):
            print(f"{key:11s}: {value}")
    else:
        print(f"\n--apply not given: {len(todo)} covers were NOT uploaded or written.")
    print(f"state: {STATE}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--only", default="")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--delay", type=float, default=1.0)
    raise SystemExit(asyncio.run(main(parser.parse_args())))
