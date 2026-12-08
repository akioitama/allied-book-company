"""Phase 4: upload and apply the high-confidence client covers.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.apply_client_image_covers              # dry run
    .venv\\Scripts\\python.exe -m scripts.apply_client_image_covers --apply --limit 5
    .venv\\Scripts\\python.exe -m scripts.apply_client_image_covers --apply --resume

Only images the matcher marked **matched / high** are considered, and only one
image per book (the highest-scoring, then largest file) so a book is never
written twice.

Every write follows the existing cover conventions:

* the original photo is preserved; a **cover-only re-encode** (JPEG, max
  1600 px long edge, EXIF-rotated) is uploaded to the existing `book-covers`
  bucket as `{CODE}_{ISBN}_client-image.jpg`;
* the stored object is read back (HTTP 200 + image type) before `books` changes;
* only `cover_image_url`, `cover_source`, `cover_checked_at` are written, via
  `Store.update_cover_if_unchanged`, so a cover that changed meanwhile is refused;
* a book whose cover the Amazon automation applied is refused outright.

Progress is checkpointed to `docs/.client-image-apply-state.json`.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from PIL import Image, ImageOps

from app.core.config import settings
from app.services.cover_import.images import ImageRejected, validate_cover
from app.services.cover_import.store import Store
from app.services.cover_pipeline import CoverHit, ensure_bucket, storage_object_exists, upload_cover_object

ROOT = Path(__file__).resolve().parents[2]
INCOMING = ROOT / "client-covers-incoming"
MATCHES = ROOT / "docs" / ".client-image-matches.json"
EXCLUSIONS = ROOT / "docs" / ".amazon-cover-exclusions.json"
STATE = ROOT / "docs" / ".client-image-apply-state.json"

COVER_SOURCE = "client-image"
MAX_EDGE = 1600
JPEG_QUALITY = 92


def load_state() -> dict[str, Any]:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {"applied": {}, "failed": {}, "skipped": {}, "refused": {}}


def save_state(state: dict[str, Any]) -> None:
    STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")


def make_cover_bytes(path: Path) -> bytes:
    """Straighten and bound the photo for use as a cover.

    The client's originals are camera photos (up to 1600 px, 100–470 KB) with the
    book filling the frame. They are rotated by EXIF, converted to RGB and
    re-encoded as JPEG with the long edge capped at 1600 px. Nothing is cropped,
    stretched or retouched, and the original file is left untouched on disk.
    """
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        width, height = img.size
        if max(width, height) > MAX_EDGE:
            scale = MAX_EDGE / max(width, height)
            img = img.resize((round(width * scale), round(height * scale)), Image.LANCZOS)
        buffer = io.BytesIO()
        img.save(buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    return buffer.getvalue()


def safe_key(code: str, isbn: str) -> str:
    code_part = "".join(c for c in (code or "book") if c.isalnum()) or "book"
    isbn_part = "".join(c for c in (isbn or "") if c.isalnum()) or "noisbn"
    return f"{code_part}_{isbn_part}_client-image"


def plan_targets(decisions: list[dict[str, Any]]) -> tuple[list[dict], list[dict]]:
    """One image per book. Returns (chosen, duplicates_not_used)."""
    groups: dict[str, list[dict]] = {}
    for decision in decisions:
        if decision["status"] != "matched" or decision["confidence"] != "high":
            continue
        book_id = (decision.get("best") or {}).get("book_id")
        if not book_id:
            continue
        groups.setdefault(book_id, []).append(decision)

    chosen: list[dict] = []
    duplicates: list[dict] = []
    for book_id, items in groups.items():
        items.sort(
            key=lambda d: (-(d["best"].get("score") or 0), -(d.get("width") or 0) * (d.get("height") or 0))
        )
        chosen.append(items[0])
        for extra in items[1:]:
            duplicates.append({**extra, "duplicate_of": items[0]["file"]})
    return chosen, duplicates


async def apply_one(
    store: Store,
    api: httpx.AsyncClient,
    decision: dict[str, Any],
    excluded: set[str],
) -> dict[str, Any]:
    """Validate -> re-encode -> upload -> read back -> conditional write."""
    best = decision.get("best") or {}
    book_id = best.get("book_id")
    path = INCOMING / decision["file"]
    if not book_id:
        return {"result": "failed", "reason": "no production book in the decision"}
    if book_id in excluded:
        return {"result": "refused", "reason": "cover applied by the Amazon automation"}

    live = await store.get_live_cover(book_id)
    if not live:
        return {"result": "failed", "reason": "book no longer exists"}

    # 1) the photo must be a genuine, usable cover (project's own rules)
    try:
        data = make_cover_bytes(path)
        validated = validate_cover(data, decision["file"])
    except ImageRejected as exc:
        return {"result": "failed", "reason": f"image rejected: {exc}"}
    except Exception as exc:  # noqa: BLE001
        return {"result": "failed", "reason": f"could not read image: {type(exc).__name__}"}

    # 2) upload to the existing bucket under the established naming convention
    code = str((best.get("code") or "") or "")
    isbn = str(best.get("isbn") or "")
    key = safe_key(code, isbn)
    await ensure_bucket(api)
    url = await upload_cover_object(api, key, CoverHit(data, validated.content_type, COVER_SOURCE))
    if not url:
        return {"result": "failed", "reason": "upload failed"}
    if not await storage_object_exists(api, url):
        return {"result": "failed", "reason": "uploaded object could not be read back"}

    # 3) only the three cover columns, and only if the cover is unchanged
    written = await store.update_cover_if_unchanged(
        book_id,
        url=url,
        source=COVER_SOURCE,
        expected_cover_url=live.get("cover_image_url"),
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
        "previous": live.get("cover_image_url"),
    }


async def main(args: argparse.Namespace) -> int:
    decisions = list(json.loads(MATCHES.read_text(encoding="utf-8"))["decisions"].values())
    excluded: set[str] = set()
    if EXCLUSIONS.exists():
        excluded = {
            c["book_id"]
            for c in json.loads(EXCLUSIONS.read_text(encoding="utf-8")).get("confirmed", [])
            if c.get("book_id")
        }

    chosen, duplicates = plan_targets(decisions)
    state = load_state()
    print(f"images received              : {len(decisions)}")
    print(f"high-confidence matches      : {sum(1 for d in decisions if d['status'] == 'matched')}")
    print(f"books to update (one image each): {len(chosen)}")
    print(f"duplicate images not used    : {len(duplicates)}")
    print(f"Amazon-protected books       : {len(excluded)}")

    if args.only:
        wanted = {c.strip() for c in args.only.split(",") if c.strip()}
        chosen = [d for d in chosen if d["file"] in wanted]
    if args.limit:
        chosen = chosen[: args.limit]
    if args.resume:
        chosen = [d for d in chosen if d["file"] not in state["applied"]]

    api_headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}
    stats = {"applied": 0, "failed": 0, "skipped": 0, "refused": 0}
    async with httpx.AsyncClient(timeout=90, headers=api_headers) as api:
        store = Store(api)
        for index, decision in enumerate(chosen, 1):
            best = decision.get("best") or {}
            label = f"{decision['file'][-24:]:24s} -> {str(best.get('title'))[:44]}"
            if not args.apply:
                print(f"  [dry] {label}")
                continue
            try:
                outcome = await apply_one(store, api, decision, excluded)
            except Exception as exc:  # noqa: BLE001
                outcome = {"result": "failed", "reason": f"{type(exc).__name__}: {exc}"}
            bucket = outcome["result"]
            stats[bucket] = stats.get(bucket, 0) + 1
            entry = {
                "file": decision["file"],
                "book_id": best.get("book_id"),
                "code": best.get("code"),
                "isbn": best.get("isbn"),
                "title": best.get("title"),
                "author": best.get("author"),
                "match_score": best.get("score"),
                **outcome,
            }
            state[bucket if bucket in state else "failed"][decision["file"]] = entry
            save_state(state)
            print(f"  [{index}/{len(chosen)}] {bucket:8s} {label}  {str(outcome.get('reason') or '')[:40]}", flush=True)
            await asyncio.sleep(args.delay)

    save_state(state)
    if args.apply:
        print("\n--- result ---")
        for key, value in stats.items():
            print(f"{key:9s}: {value}")
    else:
        print(f"\n--apply not given: {len(chosen)} covers were NOT uploaded or written.")
    print(f"state: {STATE}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--only", default="")
    parser.add_argument("--delay", type=float, default=0.3)
    raise SystemExit(asyncio.run(main(parser.parse_args())))


