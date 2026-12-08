"""Build the complete outstanding cover list from the authoritative artefacts.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.build_outstanding_cover_list

Read-only. Joins the matching decisions, both apply states (first batch + client
authorised review batch), the OCR results and the live catalogue, and classifies
every one of the 98 photos into exactly one outcome.

Writes `docs/.client-image-outstanding.json` (machine data) which the markdown
report is generated from. No production writes of any kind.
"""

from __future__ import annotations

import asyncio
import collections
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from PIL import Image, ImageOps

from app.services.cover_import.store import Store
from scripts.apply_approved_review_matches import WITHHELD

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
INCOMING = ROOT / "client-covers-incoming"
MATCHES = DOCS / ".client-image-matches.json"
OCR = DOCS / ".client-image-ocr.json"
APPLY1 = DOCS / ".client-image-apply-state.json"
APPLY2 = DOCS / ".client-image-review-apply-state.json"
EXCLUSIONS = DOCS / ".amazon-cover-exclusions.json"
OUT = DOCS / ".client-image-outstanding.json"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


async def load_books() -> dict[str, dict[str, Any]]:
    headers = {"User-Agent": "AlliedBookCoCoverAudit/1.0 (read-only)"}
    async with httpx.AsyncClient(timeout=180, headers=headers) as client:
        store = Store(client)
        rows: dict[str, dict[str, Any]] = {}
        offset = 0
        while True:
            page = await store.select(
                "books",
                {"select": "id,title,author,isbn,isbn13,cover_image_url,cover_source,metadata",
                 "order": "id", "limit": "1000", "offset": str(offset)},
            )
            for row in page:
                rows[row["id"]] = row
            if len(page) < 1000:
                break
            offset += len(page)
    return rows


def image_geometry(name: str) -> dict[str, Any]:
    path = INCOMING / name
    with Image.open(path) as img:
        width, height = ImageOps.exif_transpose(img).size
        fmt = img.format
    ratio = round(width / height, 3)
    return {
        "width": width,
        "height": height,
        "ratio": ratio,
        "orientation": "portrait" if height > width else ("landscape" if width > height else "square"),
        "format": fmt,
        "cover_shaped": 0.45 <= ratio <= 1.05,
    }


def main() -> int:
    decisions = list(load(MATCHES)["decisions"].values())
    ocr = load(OCR)["images"]
    apply1 = load(APPLY1)
    apply2 = load(APPLY2)
    applied1 = apply1.get("applied", {})
    applied2 = apply2.get("applied", {})
    failed1 = apply1.get("failed", {})
    failed2 = apply2.get("failed", {})
    withheld = apply2.get("withheld", {})

    books = asyncio.run(load_books())

    complete_files = set(applied1) | set(applied2)
    complete_books = {v["book_id"] for v in applied1.values()} | {
        v["book_id"] for v in applied2.values()
    }

    # Which book each *completed* photo covered, so a photo of an already-covered
    # book can be recognised as redundant rather than outstanding.
    covered_by: dict[str, str] = {}
    for name, entry in {**applied1, **applied2}.items():
        covered_by[entry["book_id"]] = name

    # Exact duplicate groups (identical bytes).
    by_sha: dict[str, list[str]] = collections.defaultdict(list)
    for d in decisions:
        by_sha[d["sha256"]].append(d["file"])

    rows: list[dict[str, Any]] = []
    for d in sorted(decisions, key=lambda x: x["file"]):
        name = d["file"]
        best = d.get("best") or {}
        book = books.get(best.get("book_id") or "", {})
        geo = image_geometry(name)
        record = {
            "file": name,
            "status": d["status"],
            "confidence": d["confidence"],
            "reason": d["reason"],
            "ocr": d.get("ocr_text", ""),
            "ocr_isbns": d.get("ocr_isbns", []),
            "proposed_book": {
                "book_id": best.get("book_id"),
                "title": best.get("title"),
                "author": best.get("author"),
                "isbn": best.get("isbn"),
                "code": best.get("code"),
            },
            "rivals": [
                {"title": r.get("title"), "author": r.get("author"),
                 "isbn": r.get("isbn"), "code": r.get("code"), "book_id": r.get("book_id")}
                for r in d.get("rivals", [])
            ],
            "geometry": geo,
            "current_cover_url": book.get("cover_image_url"),
            "current_cover_source": book.get("cover_source"),
            "complete": name in complete_files,
        }

        # --- outcome classification (one per photo) ------------------------
        if name in complete_files:
            record["outcome"] = "applied"
        elif name in failed1 or name in failed2:
            record["outcome"] = "image_rejected"
        elif name in withheld:
            record["outcome"] = "withheld_wrong_book"
        elif d["status"] == "not_found":
            record["outcome"] = "not_in_catalogue"
        elif d["status"] == "ambiguous":
            record["outcome"] = "ambiguous"
        elif d["status"] == "review":
            record["outcome"] = "review_pending"
        else:
            record["outcome"] = "other"
        rows.append(record)

    OUT.write_text(
        json.dumps({"total": len(rows), "rows": rows}, indent=1, ensure_ascii=False),
        encoding="utf-8",
    )
    counts = collections.Counter(r["outcome"] for r in rows)
    print(f"total photos        : {len(rows)}")
    for outcome, count in counts.most_common():
        print(f"  {outcome:22s} {count}")
    print(f"distinct books completed: {len(complete_books)}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

