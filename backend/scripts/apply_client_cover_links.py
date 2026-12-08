"""Apply validated client covers to production (Step 5).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.apply_client_cover_links                # dry run
    .venv\\Scripts\\python.exe -m scripts.apply_client_cover_links --apply --limit 20
    .venv\\Scripts\\python.exe -m scripts.apply_client_cover_links --apply --resume

Follows the cover-import conventions exactly:

* the image goes into the existing `book-covers` bucket as
  `{CODE}_{ISBN}_client.jpg` (`x-upsert: false`, so an existing object is never
  overwritten);
* the stored object is read back (HTTP 200 + image content type) before `books`
  is touched;
* only `cover_image_url`, `cover_source` and `cover_checked_at` are written, and
  only if `cover_image_url` is still exactly the value the plan validated
  (`update_cover_if_unchanged`) - a cover that changed meanwhile is left alone;
* a book whose cover the Amazon automation applied can never be written: the
  plan marks those `excluded`, and the write is refused a second time here.

Every attempt is recorded in `docs/.client-cover-apply-state.json`, so the run
stops and resumes safely (`--resume` skips anything already applied).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.core.config import settings
from app.services.cover_import.images import validate_cover
from app.services.cover_import.store import Store
from app.services.cover_pipeline import CoverHit, ensure_bucket, storage_object_exists, upload_cover_object
from scripts.validate_client_cover_links import HEADERS, fetch

ROOT = Path(__file__).resolve().parents[2]
PLAN = ROOT / "docs" / ".client-cover-plan.json"
EXCLUSIONS = ROOT / "docs" / ".amazon-cover-exclusions.json"
STATE = ROOT / "docs" / ".client-cover-apply-state.json"

# The value written to `books.cover_source` for these covers. Mirrors the
# manual-upload convention (`manual`, `{code}_{isbn}_manual.jpg`) but names the
# client sheet, so the origin of the artwork stays visible in production.
COVER_SOURCE = "client-excel"

# Codes withdrawn from the plan after validation (each is reported in Group C).
# J3131: the sheet's ISBN equals the book's `isbn13` while the record's `isbn`
# column holds a different number, so the correct edition could not be proven.
WITHDRAWN = {"J3131"}


def load_state() -> dict[str, Any]:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {"applied": {}, "failed": {}, "skipped": {}}


def save_state(state: dict[str, Any]) -> None:
    STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")


async def apply_one(
    store: Store, client: httpx.AsyncClient, record: dict[str, Any], excluded: set[str]
) -> dict[str, Any]:
    """Download -> validate -> upload -> read back -> conditional write."""
    book_id = record["book_id"]
    if book_id in excluded:
        return {"result": "refused", "reason": "book's cover was applied by the Amazon automation"}

    live = await store.get_live_cover(book_id)
    if not live:
        return {"result": "failed", "reason": "book no longer exists"}
    if (live.get("cover_image_url") or "") != (record.get("previous_cover_url") or ""):
        return {
            "result": "skipped",
            "reason": "the book's cover changed since validation — left untouched",
            "live_cover_url": live.get("cover_image_url"),
        }

    image = await fetch(client, record["image_url"])
    if not image.ok or not image.is_image:
        return {"result": "failed", "reason": f"image re-download failed (HTTP {image.status})"}
    if hashlib.sha1(image.body).hexdigest() != record["image_sha1"]:
        return {"result": "failed", "reason": "image changed at the source since validation"}
    try:
        validated = validate_cover(image.body, record["image_url"])
    except Exception as exc:  # noqa: BLE001
        return {"result": "failed", "reason": f"image failed re-validation: {exc}"}

    key = record["object_key"]
    await ensure_bucket(client)
    url = await upload_cover_object(
        client, key, CoverHit(image.body, validated.content_type, COVER_SOURCE)
    )
    if not url:
        return {"result": "failed", "reason": "the image could not be stored"}
    if not await storage_object_exists(client, url):
        return {"result": "failed", "reason": "the stored image could not be read back"}

    written = await store.update_cover_if_unchanged(
        book_id,
        url=url,
        source=COVER_SOURCE,
        expected_cover_url=record.get("previous_cover_url"),
    )
    if not written:
        return {"result": "skipped", "reason": "cover changed at write time — left untouched"}

    check = await store.get_live_cover(book_id)
    if (check or {}).get("cover_image_url") != url:
        return {"result": "failed", "reason": "the write did not stick"}
    return {
        "result": "applied",
        "cover_url": url,
        "cover_source": COVER_SOURCE,
        "width": validated.width,
        "height": validated.height,
        "bytes": validated.bytes,
        "previous": record.get("previous_cover_url"),
    }


async def main(args: argparse.Namespace) -> int:
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    exclusions = json.loads(Path(args.exclusions).read_text(encoding="utf-8"))
    excluded = {c["book_id"] for c in exclusions.get("confirmed", []) if c.get("book_id")}
    ready = [r for r in plan["rows"] if r.get("status") == "ready" and r["code"] not in WITHDRAWN]

    state = load_state()
    todo = [r for r in ready if not (args.resume and r["code"] in state["applied"])]
    if args.only:
        wanted = {c.strip().upper() for c in args.only.split(",") if c.strip()}
        todo = [r for r in todo if r["code"] in wanted]
    if args.limit:
        todo = todo[: args.limit]
    print(f"plan ready       : {len(ready)}")
    print(f"to process       : {len(todo)}  (already applied: {len(state['applied'])})")

    stats: dict[str, int] = {"applied": 0, "failed": 0, "skipped": 0, "refused": 0}
    # Two clients: artwork is fetched as a browser would (some shops block
    # scripted agents), while database calls go out with the backend's own
    # User-Agent — Supabase rejects a secret key presented with a *browser*
    # User-Agent ("Forbidden use of secret API key in browser").
    api_headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}
    async with httpx.AsyncClient(timeout=60, headers=HEADERS) as client:
        async with httpx.AsyncClient(timeout=60, headers=api_headers) as api:
            store = Store(api)
            for index, record in enumerate(todo, 1):
                if not args.apply:
                    print(f"  [dry] {record['code']:8s} {record['isbn']:14s} {str(record['title'])[:50]}")
                    continue
                try:
                    outcome = await apply_one(store, client, record, excluded)
                except Exception as exc:  # noqa: BLE001
                    outcome = {"result": "failed", "reason": f"{type(exc).__name__}: {exc}"}
                bucket = outcome["result"]
                stats[bucket] = stats.get(bucket, 0) + 1
                entry = {
                    "code": record["code"],
                    "isbn": record["isbn"],
                    "book_id": record["book_id"],
                    "title": record["title"],
                    "image_url": record["image_url"],
                    **outcome,
                }
                if bucket == "applied":
                    state["applied"][record["code"]] = entry
                elif bucket == "skipped":
                    state["skipped"][record["code"]] = entry
                else:
                    state["failed"][record["code"]] = entry
                save_state(state)
                print(
                    f"  [{index}/{len(todo)}] {record['code']:8s} {bucket:8s} "
                    f"{str(outcome.get('reason') or outcome.get('cover_url'))[:70]}",
                    flush=True,
                )
                await asyncio.sleep(args.delay)

    if args.apply:
        print("\n--- result ---")
        for key, value in stats.items():
            print(f"{key:9s}: {value}")
    else:
        print(f"\n--apply not given: {len(todo)} covers were NOT uploaded or written.")
    print(f"state: {STATE}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", default=str(PLAN))
    parser.add_argument("--exclusions", default=str(EXCLUSIONS))
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--only", default="", help="comma-separated CODEs")
    parser.add_argument("--delay", type=float, default=0.4)
    raise SystemExit(asyncio.run(main(parser.parse_args())))
