"""Verify the 9 authorised covers against live production (read-only).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.verify_authorised_landscape_covers

For each applied book: re-read the row, confirm `cover_source` is `client-image`
and the URL is the uploaded file, download it (HTTP 200 + image type), decode it,
and confirm the stored artwork matches the client photograph it came from by
comparing decoded pixel dimensions with the re-encoded upload.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from PIL import Image, ImageOps

from app.services.cover_import.store import Store

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
STATE = DOCS / ".client-image-landscape-apply-state.json"
INCOMING = ROOT / "client-covers-incoming"
OUT = DOCS / ".client-image-landscape-verification.json"


def source_dims(path: Path) -> tuple[int, int]:
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img)
        return img.size


async def main() -> int:
    state = json.loads(STATE.read_text(encoding="utf-8"))
    applied = state.get("applied", {})
    results: list[dict] = []
    headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}

    async with httpx.AsyncClient(timeout=90, headers=headers) as api:
        store = Store(api)
        async with httpx.AsyncClient(timeout=60) as images:
            for sku, entry in sorted(applied.items()):
                row = await store.select_one(
                    "books",
                    {"select": "id,title,isbn,isbn13,cover_image_url,cover_source,metadata",
                     "id": f"eq.{entry['book_id']}"},
                )
                problems: list[str] = []
                record = {
                    "sku": sku,
                    "book_id": entry["book_id"],
                    "file": entry["file"],
                    "declared_title": entry["declared_title"],
                }
                if not row:
                    record["verdict"] = "book missing"
                    results.append(record)
                    continue
                record["catalogue_title"] = row.get("title")
                record["isbn"] = row.get("isbn13") or row.get("isbn")
                record["catalogue_sku"] = (row.get("metadata") or {}).get("sku")
                record["cover_source"] = row.get("cover_source")
                record["cover_url"] = row.get("cover_image_url")

                if (row.get("metadata") or {}).get("sku") != sku:
                    problems.append("SKU mismatch")
                if row.get("cover_source") != "client-image":
                    problems.append(f"cover_source is {row.get('cover_source')!r}")
                if row.get("cover_image_url") != entry.get("cover_url"):
                    problems.append("cover URL is not the uploaded file")

                res = await images.get(row.get("cover_image_url") or "")
                record["http"] = res.status_code
                if res.status_code != 200 or not res.headers.get("content-type", "").startswith("image/"):
                    problems.append(f"HTTP {res.status_code}")
                else:
                    try:
                        with Image.open(io.BytesIO(res.content)) as img:
                            img.load()
                            stored = img.size
                        record["stored_size"] = f"{stored[0]}x{stored[1]}"
                        record["sha256"] = hashlib.sha256(res.content).hexdigest()[:16]
                        # Association check: the stored cover must be the same
                        # artwork dimensions as the client photograph.
                        original = source_dims(INCOMING / entry["file"])
                        scaled = max(original) > 1600
                        expected = (
                            (round(original[0] * 1600 / max(original)), round(original[1] * 1600 / max(original)))
                            if scaled else original
                        )
                        record["source_size"] = f"{original[0]}x{original[1]}"
                        if stored != expected:
                            problems.append(f"artwork size {stored} != expected {expected}")
                    except Exception as exc:  # noqa: BLE001
                        problems.append(f"decode failed ({exc.__class__.__name__})")
                record["verdict"] = "verified" if not problems else "; ".join(problems)
                results.append(record)

    ok = sum(1 for r in results if r["verdict"] == "verified")
    OUT.write_text(json.dumps({"checked": len(results), "verified": ok, "results": results},
                              indent=1, ensure_ascii=False), encoding="utf-8")
    for r in results:
        print(f"  {r['sku']:6s} {r['verdict']:10s} {str(r.get('catalogue_title'))[:42]:42s} "
              f"{r.get('catalogue_sku')} {r.get('isbn')} {r.get('stored_size')}")
    print(f"\nchecked {len(results)}  verified {ok}  problems {len(results) - ok}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
