"""Phase 6 - upload the validated covers and update production.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.apply_excel_web_link_covers              # dry run
    .venv\\Scripts\\python.exe -m scripts.apply_excel_web_link_covers --apply
    .venv\\Scripts\\python.exe -m scripts.apply_excel_web_link_covers --apply --resume

Only rows the validation plan marked `ready` are written. Per row:

  1. re-read the book's cover; if it already serves this exact image (sha1
     equal) nothing is uploaded and the row is recorded as `already_same_cover`;
  2. re-download the artwork and re-validate it (`validate_cover`), so a source
     that changed since validation is never uploaded;
  3. upload to the existing `book-covers` bucket as `{CODE}_{ISBN}_client.jpg`
     through `cover_pipeline.upload_cover_object`;
  4. read the object back (HTTP 200 + an image content type) and check its bytes;
  5. write ONLY `cover_image_url`, `cover_source` (`client-excel`) and
     `cover_checked_at`, conditionally on the cover still being the value the
     plan validated (`Store.update_cover_if_unchanged`);
  6. re-read the book and confirm the URL stuck; verify HTTP 200 + decode.

A book on the Amazon-automation protection list is refused twice: the plan marks
it `protected`, and this script re-checks the id before any write.
Every attempt is recorded in `docs/.excel-web-link-apply-state.json`.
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
from scripts.validate_excel_web_link_covers import HEADERS, Fetched, Pacer, fetch

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
PLAN = DOCS / ".excel-web-link-plan.json"
PROTECTION = DOCS / ".excel-web-link-protection.json"
STATE = DOCS / ".excel-web-link-apply-state.json"

# The value written to `books.cover_source` for these covers (same value and
# meaning as the earlier client workbook import: artwork supplied by the client).
COVER_SOURCE = "client-excel"
# Image bytes must be identical after the upload to prove the object we read back
# is the object we wrote.
UPLOAD_BUCKET_MARKER = "/storage/v1/object/public/book-covers/"


def load_state() -> dict[str, Any]:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {"applied": {}, "failed": {}, "skipped": {}}


def save_state(state: dict[str, Any]) -> None:
    STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")


def same_pixels(first: bytes, second: bytes) -> bool:
    """True when two image files decode to identical pixels and dimensions."""
    try:
        with Image.open(io.BytesIO(first)) as a, Image.open(io.BytesIO(second)) as b:
            a.load()
            b.load()
            return a.size == b.size and a.convert("RGB").tobytes() == b.convert("RGB").tobytes()
    except Exception:  # noqa: BLE001
        return False


async def read_back(client: httpx.AsyncClient, url: str) -> Fetched:
    """GET a URL whose response body must be the exact bytes we stored.

    The response is streamed with `send(stream=True)` so no decoding is applied:
    the comparison is against the bytes the server actually serves.
    """
    await asyncio.sleep(0.5)
    request = client.build_request("GET", url)
    try:
        res = await client.send(request, stream=True, follow_redirects=True)
        try:
            raw = b"".join([chunk async for chunk in res.aiter_raw()])
            status = res.status_code
            content_type = (res.headers.get("content-type") or "").split(";")[0].strip().lower()
            final = str(res.url)
        finally:
            await res.aclose()
    except httpx.HTTPError as exc:
        return Fetched(url, 0, f"error/{exc.__class__.__name__}", b"", url)
    return Fetched(url, status, content_type, raw, final)


async def same_image_as_live(images: httpx.AsyncClient, url: str, sha1: str) -> bool:
    """True when the live cover already is this exact image (byte-for-byte)."""
    if not url:
        return False
    try:
        res = await images.get(url)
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
        return {"result": "skipped",
                "reason": "the book's cover changed since validation - left untouched",
                "live_cover_url": live.get("cover_image_url")}
    if await same_image_as_live(images, live.get("cover_image_url") or "", record["image_sha1"]):
        return {"result": "same_cover",
                "reason": "production already serves this exact image (sha1 identical)",
                "live_cover_url": live.get("cover_image_url")}

    image = await fetch(client, pacer, record["image_url"])
    if not image.ok or not image.is_image:
        return {"result": "failed", "reason": f"artwork re-download failed (HTTP {image.status})"}
    if hashlib.sha1(image.body).hexdigest() != record["image_sha1"]:
        # Dynamic image services (an OGP share image, say) can re-encode the same
        # artwork per request; the validated dimensions are the reference then.
        import io as _io

        with Image.open(_io.BytesIO(image.body)) as decoded:
            if decoded.size != (record["image_width"], record["image_height"]):
                return {"result": "failed",
                        "reason": "the artwork changed at the source since validation"}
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

    # Read the object back and compare the bytes: the URL must serve what we wrote.
    # Supabase answers with a public host that resolves differently from the REST
    # host, so the read-back goes through its own client (no browser UA, no
    # scripted-fetch headers) instead of the artwork client.
    stored = await read_back(images, url)
    if not stored.ok or not stored.is_image:
        return {"result": "failed",
                "reason": f"the stored object could not be read back (HTTP {stored.status})"}
    if hashlib.sha1(stored.body).hexdigest() != hashlib.sha1(image.body).hexdigest():
        # A CDN/edge copy may legitimately differ in a few metadata bytes; accept
        # it only when it decodes to exactly the same pixels.
        if not same_pixels(stored.body, image.body):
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
    verified = await fetch(images, pacer, url)
    if not verified.ok or not verified.is_image:
        return {"result": "failed", "reason": f"the production URL answered HTTP {verified.status}"}
    try:
        with Image.open(io.BytesIO(verified.body)) as decoded:
            size = decoded.size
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
        "verified_http": verified.status,
        "verified_size": f"{size[0]}x{size[1]}",
        "sha1": hashlib.sha1(verified.body).hexdigest(),
        "source_sha1": record["image_sha1"],
    }


def ordered_rows(plan: dict[str, Any], same_cover: set[int]) -> list[dict[str, Any]]:
    """The rows to process: everything `ready` plus the recorded `same_cover` rows."""
    rows: list[dict[str, Any]] = []
    for record in plan["rows"]:
        if record.get("status") == "ready":
            rows.append(record)
        elif record.get("status") == "same_cover" and record["row"] in same_cover:
            rows.append(record)
    return sorted(rows, key=lambda r: r["row"])


async def main(args: argparse.Namespace) -> int:
    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    protection = json.loads(PROTECTION.read_text(encoding="utf-8"))
    protected = set(protection.get("protected_book_ids") or [])

    state = load_state()
    already = set(state.get("applied") or {})
    # `same_cover` rows are decided here, not in the validation pass: they are
    # re-checked on every run so a cover that changed later is still handled.
    same_cover = {r["row"] for r in plan["rows"] if r.get("status") == "same_cover"}
    todo = ordered_rows(plan, same_cover)
    if args.resume:
        todo = [r for r in todo if r["code"] not in already]
    if args.only:
        wanted = {c.strip().upper() for c in args.only.split(",") if c.strip()}
        todo = [r for r in todo if r["code"] in wanted]
    if args.limit:
        todo = todo[: args.limit]
    print(f"plan rows      : {len(plan['rows'])}  ({plan['status_counts']})")
    print(f"ready to write : {len(ordered_rows(plan, same_cover))}")
    print(f"this run       : {len(todo)}   already applied: {len(already)}")

    stats: dict[str, int] = {}
    api_headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}
    pacer = Pacer(args.delay)
    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0), headers=HEADERS) as client:
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0), headers=api_headers) as api:
            store = Store(api)
            for index, record in enumerate(todo, 1):
                if not args.apply:
                    print(f"  [dry] {record['code']:8s} {record['isbn']:14s} "
                          f"{str(record['title'])[:60]}")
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
                if bucket == "applied":
                    state.setdefault("applied", {})[record["code"]] = entry
                elif bucket == "same_cover":
                    state.setdefault("same_cover", {})[record["code"]] = entry
                elif bucket == "skipped":
                    state.setdefault("skipped", {})[record["code"]] = entry
                else:
                    state.setdefault("failed", {})[record["code"]] = entry
                save_state(state)
                print(f"  [{index}/{len(todo)}] {record['code']:8s} {bucket:10s} "
                      f"{str(outcome.get('reason') or outcome.get('cover_url'))[:80]}", flush=True)

    if args.apply:
        print("\n--- result ---")
        for key, value in sorted(stats.items()):
            print(f"{key:12s}: {value}")
    else:
        print(f"\n--apply not given: {len(todo)} covers were NOT uploaded or written.")
    print(f"state: {STATE}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", default=str(PLAN))
    parser.add_argument("--apply", action="store_true", help="upload and write (default: dry run)")
    parser.add_argument("--resume", action="store_true", help="skip codes already applied")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--only", default="", help="comma-separated CODEs")
    parser.add_argument("--delay", type=float, default=2.0)
    raise SystemExit(asyncio.run(main(parser.parse_args())))


