"""Inspect the `book_covers` folder against the production catalogue (read-only).

    cd backend
    .venv\\Scripts\\python.exe -m scripts._inspect_book_covers_folder

Writes `docs/.book-covers-folder-inspection.json` with, for every image, the
best production candidates (title similarity, sku, isbn, cover columns). It
never writes to Supabase or Storage: this is the matching evidence used to
build the explicit, verified target list.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import BookLookup
from app.services.cover_import.title_match import title_similarity

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "book_covers"
OUT = ROOT / "docs" / ".book-covers-folder-inspection.json"
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}


async def main() -> int:
    files = sorted(p for p in FOLDER.iterdir() if p.suffix.lower() in IMAGE_EXT)
    async with httpx.AsyncClient(timeout=120) as client:
        store = BookLookup(client)
        books = await store.all_books()

    report = []
    for path in files:
        stem = path.stem
        scored = []
        for book in books:
            score = title_similarity(stem, book.get("title"))
            if score >= 0.55:
                scored.append(
                    {
                        "score": score,
                        "id": book["id"],
                        "title": book.get("title"),
                        "author": book.get("author"),
                        "isbn": book.get("isbn"),
                        "isbn13": book.get("isbn13"),
                        "sku": (book.get("metadata") or {}).get("sku"),
                        "slug": book.get("slug"),
                        "cover_image_url": book.get("cover_image_url"),
                        "cover_source": book.get("cover_source"),
                    }
                )
        scored.sort(key=lambda r: -r["score"])
        report.append(
            {
                "file": path.name,
                "stem": stem,
                "bytes": path.stat().st_size,
                "candidates": scored[:6],
            }
        )

    OUT.write_text(json.dumps({"books": len(books), "images": report}, indent=1, ensure_ascii=False),
                   encoding="utf-8")
    for entry in report:
        print(f"\n{entry['file']}")
        if not entry["candidates"]:
            print("   !! no candidate")
        for cand in entry["candidates"][:4]:
            print(
                f"   {cand['score']:.2f}  {str(cand['sku']):8s} {cand['id'][:8]} "
                f"{str(cand['title'])[:70]:70s} | {cand['author']} | {cand['isbn']}/{cand['isbn13']}"
            )
    print(f"\nwritten: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
