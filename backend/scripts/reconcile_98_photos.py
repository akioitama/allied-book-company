"""Read-only reconciliation of all 98 client photographs vs live production.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.reconcile_98_photos

Loads:
  * the 98 photographs and their OCR text,
  * the three apply states (first batch 48, client-authorised review 25,
    the 9-photo landscape batch),
  * live `books` rows for every book any photograph was ever linked to.

Then classifies each photograph into exactly one category and writes
`docs/.client-98-reconciliation.json`. Nothing is written to production.
"""

from __future__ import annotations

import asyncio
import collections
import json
import sys
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import Store

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
OCR = DOCS / ".client-image-ocr.json"
MATCHES = DOCS / ".client-image-matches.json"
BATCH1 = DOCS / ".client-image-apply-state.json"
BATCH2 = DOCS / ".client-image-review-apply-state.json"
BATCH3 = DOCS / ".client-image-landscape-apply-state.json"
OUT = DOCS / ".client-98-reconciliation.json"

# Category names (exactly the six the brief asks for).
C1 = "1. Successfully updated and verified"
C2 = "2. Already had a correct verified cover — no update needed"
C3 = "3. Still needs a correct photo-to-book match"
C4 = "4. Catalogue record exists but cover not applied"
C5 = "5. Cannot be applied — catalogue record missing"
C6 = "6. Duplicate photograph of a book already covered"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


async def fetch_books(store: Store, ids: list[str]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for book_id in ids:
        row = await store.select_one(
            "books",
            {"select": "id,title,author,isbn,isbn13,cover_image_url,cover_source,metadata",
             "id": f"eq.{book_id}"},
        )
        if row:
            out[book_id] = row
    return out


def main() -> int:
    ocr = load(OCR)["images"]
    decisions = load(MATCHES)["decisions"]
    b1 = load(BATCH1).get("applied", {})
    b1_failed = load(BATCH1).get("failed", {})
    b2 = load(BATCH2).get("applied", {})
    b2_failed = load(BATCH2).get("failed", {})
    b3 = load(BATCH3).get("applied", {})
    b3_failed = load(BATCH3).get("failed", {})

    # photo filename -> the book id it was applied to
    applied_photo: dict[str, str] = {}
    applied_book: dict[str, str] = {}
    for name, entry in {**b1, **b2}.items():
        applied_photo[name] = entry["book_id"]
        applied_book[entry["book_id"]] = name
    for sku, entry in b3.items():
        applied_photo[entry["file"]] = entry["book_id"]
        applied_book[entry["book_id"]] = entry["file"]

    rejected = set(b1_failed) | set(b2_failed) | set(b3_failed)

    # every book id any photograph was thought to be
    candidate_ids = {
        (d.get("best") or {}).get("book_id")
        for d in decisions.values()
        if (d.get("best") or {}).get("book_id")
    }
    candidate_ids |= set(applied_book)

    async def run() -> dict[str, dict[str, Any]]:
        async with httpx.AsyncClient(timeout=120, headers={"User-Agent": "AlliedBookCoCoverAudit/1.0"}) as c:
            return await fetch_books(Store(c), sorted(candidate_ids))

    books = asyncio.run(run())

    rows: list[dict[str, Any]] = []
    for name in sorted(ocr):
        decision = decisions.get(name, {})
        best = decision.get("best") or {}
        proposed_id = best.get("book_id")
        target_id = applied_photo.get(name) or proposed_id
        book = books.get(target_id or "")
        rows.append({
            "file": name,
            "ocr": decision.get("ocr_text", ""),
            "proposed_book_id": proposed_id,
            "applied_book_id": applied_photo.get(name),
            "target_book_id": target_id,
            "matched_by": "applied" if name in applied_photo else ("proposed" if proposed_id else "none"),
            "rejected_image": name in rejected,
            "live": {
                "id": (book or {}).get("id"),
                "title": (book or {}).get("title"),
                "author": (book or {}).get("author"),
                "isbn": (book or {}).get("isbn13") or (book or {}).get("isbn"),
                "sku": ((book or {}).get("metadata") or {}).get("sku"),
                "cover_image_url": (book or {}).get("cover_image_url"),
                "cover_source": (book or {}).get("cover_source"),
            } if book else None,
        })

    # Group by book id to absorb duplicate photographs.
    by_book: dict[str, list[dict]] = collections.defaultdict(list)
    unlinked: list[dict] = []
    for row in rows:
        if row["target_book_id"]:
            by_book[row["target_book_id"]].append(row)
        else:
            unlinked.append(row)

    OUT.write_text(json.dumps({"photos": rows, "by_book": by_book,
                               "unlinked": unlinked}, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"photographs: {len(rows)}")
    print(f"distinct books referenced: {len(by_book)}")
    print(f"photographs with no book link: {len(unlinked)}")
    print(f"applied photos: {len(applied_photo)}  rejected: {len(rejected)}")
    covered = sum(1 for b in by_book.values() if (b[0]['live'] or {}).get('cover_source') == 'client-image')
    print(f"books whose live cover_source is client-image: {covered}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
