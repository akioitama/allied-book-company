"""Apply the 9 client-authorised cover photographs (landscape included).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.apply_authorised_landscape_covers            # dry run
    .venv\\Scripts\\python.exe -m scripts.apply_authorised_landscape_covers --apply

The client confirmed the existing photographs are acceptable, including the four
taken sideways, so for this batch the aspect-ratio rule is waived. Everything else
is unchanged and is the project's own workflow:

  * the image is EXIF-straightened, bounded to 1600 px and re-encoded as JPEG;
  * it is uploaded to the existing `book-covers` bucket as
    `{SKU}_{ISBN}_client-image.jpg`;
  * the stored object is read back (HTTP 200 + image type) before `books` changes;
  * only `cover_image_url`, `cover_source` and `cover_checked_at` are written, via
    `Store.update_cover_if_unchanged`, so a cover that changed meanwhile is refused;
  * an Amazon-automation cover is always refused.

Quantity Surveying (Civil) is deliberately excluded: the book has no catalogue
record, and no record may be invented.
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

from app.services.cover_import.store import Store
from app.services.cover_pipeline import CoverHit, ensure_bucket, storage_object_exists, upload_cover_object

ROOT = Path(__file__).resolve().parents[2]
INCOMING = ROOT / "client-covers-incoming"
EXCLUSIONS = ROOT / "docs" / ".amazon-cover-exclusions.json"
STATE = ROOT / "docs" / ".client-image-landscape-apply-state.json"

COVER_SOURCE = "client-image"
MAX_EDGE = 1600
JPEG_QUALITY = 92
MIN_EDGE = 150          # minimum short/long edge accepted (quality floor only)

# One entry per positively identified book: sku + ISBN were verified against the
# live catalogue (see the report). `file` is the client photograph for that book.
TARGETS: list[dict[str, str]] = [
    {"file": "WhatsApp Image 2026-12-08 at 8.47.37 PM (1).jpeg", "sku": "D9087", "isbn": "9789332508248",
     "title": "Building Construction Metric (Volume 3), 5th Edition", "note": "landscape (client-approved)"},
    {"file": "WhatsApp Image 2026-12-08 at 8.47.56 PM (1).jpeg", "sku": "I2901", "isbn": "9789673498321",
     "title": "Object-Oriented Programming in C++, 4th Edition", "note": "landscape (client-approved)"},
    {"file": "WhatsApp Image 2026-12-08 at 8.48.03 PM.jpeg", "sku": "D1444", "isbn": "9789332508231",
     "title": "Building Construction Metric (Volume 1), 5th Edition", "note": "landscape (client-approved)"},
    {"file": "WhatsApp Image 2026-12-08 at 8.48.05 PM.jpeg", "sku": "D9086", "isbn": "9789332509344",
     "title": "Building Construction Metric (Volume 2), 4th Edition", "note": "landscape (client-approved)"},
    {"file": "WhatsApp Image 2026-12-08 at 8.47.35 PM (1).jpeg", "sku": "I2903", "isbn": "9789673498239",
     "title": "Discrete-Time Signal Processing, 3rd Edition", "note": "edition confirmed by client"},
    {"file": "WhatsApp Image 2026-12-08 at 8.47.40 PM.jpeg", "sku": "J5696", "isbn": "9781292471167",
     "title": "Electronics Fundamentals 9th Ed (Global Edition)", "note": "Malaysia/Global printing confirmed by client"},
    {"file": "WhatsApp Image 2026-12-08 at 8.47.48 PM (1).jpeg", "sku": "I1843", "isbn": "9789698633165",
     "title": "Concrete Structures, Part I, 4th Edition", "note": "part confirmed by client"},
    {"file": "WhatsApp Image 2026-12-08 at 8.47.48 PM.jpeg", "sku": "I1842", "isbn": "9789698633172",
     "title": "Concrete Structures, Part II, 4th Edition", "note": "part confirmed by client"},
    {"file": "WhatsApp Image 2026-12-08 at 8.47.57 PM.jpeg", "sku": "J5332", "isbn": "9789672864127",
     "title": "Digital Design with Verilog/VHDL, 6th Edition", "note": "edition confirmed by client"},
]


def load_state() -> dict[str, Any]:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {"applied": {}, "failed": {}, "skipped": {}, "refused": {}}


def save_state(state: dict[str, Any]) -> None:
    STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")


def make_cover_bytes(path: Path) -> tuple[bytes, dict[str, Any]]:
    """Straighten, bound and re-encode the photograph as a JPEG cover.

    The aspect ratio is preserved exactly as supplied — the client approved the
    sideways photographs, so nothing is rotated or cropped here.
    """
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        width, height = img.size
        if max(width, height) > MAX_EDGE:
            scale = MAX_EDGE / max(width, height)
            img = img.resize((round(width * scale), round(height * scale)), Image.LANCZOS)
        buffer = io.BytesIO()
        img.save(buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    data = buffer.getvalue()

    # Quality floor only: the file must decode, be a real size and carry artwork.
    with Image.open(io.BytesIO(data)) as check:
        check.load()
        w, h = check.size
    if min(w, h) < MIN_EDGE:
        raise ValueError(f"image too small ({w}x{h}px)")
    return data, {"width": w, "height": h, "bytes": len(data),
                  "ratio": round(w / h, 3),
                  "orientation": "landscape" if w > h else "portrait"}


def object_key(sku: str, isbn: str) -> str:
    safe_sku = "".join(ch for ch in sku if ch.isalnum()) or "book"
    safe_isbn = "".join(ch for ch in isbn if ch.isalnum()) or "noisbn"
    return f"{safe_sku}_{safe_isbn}_client-image"


async def apply_one(api: httpx.AsyncClient, store: Store, target: dict[str, str],
                    excluded: set[str]) -> dict[str, Any]:
    book = await store.select_one(
        "books",
        {"select": "id,title,author,isbn,isbn13,cover_image_url,cover_source,metadata",
         "or": f"(isbn.eq.{target['isbn']},isbn13.eq.{target['isbn']})", "limit": "1"},
    )
    if not book:
        return {"result": "failed", "reason": f"no catalogue record for ISBN {target['isbn']}"}
    if book["id"] in excluded:
        return {"result": "refused", "reason": "Amazon-automation cover — protected"}
    meta = book.get("metadata") or {}
    if str(meta.get("sku") or "").upper() != target["sku"].upper():
        return {"result": "failed",
                "reason": f"ISBN {target['isbn']} belongs to SKU {meta.get('sku')}, not {target['sku']}"}

    path = INCOMING / target["file"]
    if not path.exists():
        return {"result": "failed", "reason": "photograph not found"}
    try:
        data, info = make_cover_bytes(path)
    except Exception as exc:  # noqa: BLE001
        return {"result": "failed", "reason": f"image unusable: {exc}"}

    key = object_key(target["sku"], target["isbn"])
    await ensure_bucket(api)
    url = await upload_cover_object(api, key, CoverHit(data, "image/jpeg", COVER_SOURCE))
    if not url:
        return {"result": "failed", "reason": "upload failed"}
    if not await storage_object_exists(api, url):
        return {"result": "failed", "reason": "uploaded object could not be read back"}

    written = await store.update_cover_if_unchanged(
        book["id"], url=url, source=COVER_SOURCE,
        expected_cover_url=book.get("cover_image_url"),
    )
    if not written:
        return {"result": "skipped", "reason": "cover changed at write time — left untouched"}

    check = await store.get_live_cover(book["id"])
    if (check or {}).get("cover_image_url") != url:
        return {"result": "failed", "reason": "the write did not stick"}
    return {
        "result": "applied",
        "book_id": book["id"],
        "catalogue_title": book.get("title"),
        "author": book.get("author"),
        "isbn": book.get("isbn13") or book.get("isbn"),
        "sku": meta.get("sku"),
        "previous_cover": book.get("cover_image_url"),
        "cover_url": url,
        "cover_source": COVER_SOURCE,
        **info,
    }


async def main(args: argparse.Namespace) -> int:
    excluded: set[str] = set()
    if EXCLUSIONS.exists():
        excluded = {
            c["book_id"]
            for c in json.loads(EXCLUSIONS.read_text(encoding="utf-8")).get("confirmed", [])
            if c.get("book_id")
        }

    state = load_state()
    targets = TARGETS
    if args.resume:
        targets = [t for t in targets if t["sku"] not in state["applied"]]

    print(f"authorised books            : {len(TARGETS)}")
    print(f"to process                  : {len(targets)}")
    print(f"Amazon-protected records    : {len(excluded)} (all excluded from this batch)")
    print("Note: Quantity Surveying (Civil) is NOT in this batch — no catalogue record exists.")
    print()

    stats = {"applied": 0, "failed": 0, "skipped": 0, "refused": 0}
    api_headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}
    async with httpx.AsyncClient(timeout=90, headers=api_headers) as api:
        store = Store(api)
        for index, target in enumerate(targets, 1):
            label = f"{target['sku']:6s} {target['title'][:44]:44s}"
            if not args.apply:
                print(f"  [dry] {label} <- {target['file'][-22:]}")
                continue
            try:
                outcome = await apply_one(api, store, target, excluded)
            except Exception as exc:  # noqa: BLE001
                outcome = {"result": "failed", "reason": f"{type(exc).__name__}: {exc}"}
            bucket = outcome["result"]
            stats[bucket] = stats.get(bucket, 0) + 1
            state[bucket][target["sku"]] = {
                "file": target["file"],
                "declared_title": target["title"],
                "note": target["note"],
                **outcome,
            }
            save_state(state)
            print(f"  [{index}/{len(targets)}] {bucket:8s} {label} {str(outcome.get('reason') or '')[:34]}",
                  flush=True)
            await asyncio.sleep(args.delay)

    save_state(state)
    if args.apply:
        print("\n--- result ---")
        for key, value in stats.items():
            print(f"{key:9s}: {value}")
    else:
        print(f"\n--apply not given: {len(targets)} covers were NOT uploaded or written.")
    print(f"state: {STATE}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--delay", type=float, default=0.3)
    raise SystemExit(asyncio.run(main(parser.parse_args())))


