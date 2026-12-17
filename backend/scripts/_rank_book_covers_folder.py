"""Rank catalogue rows for each `book_covers` filename using token overlap (read-only).

    cd backend
    .venv\\Scripts\\python.exe -m scripts._rank_book_covers_folder

Prints, per image, the catalogue rows that contain EVERY significant word of
the file name, then the best partial overlaps. Writes
`docs/.book-covers-folder-rank.json`. Nothing in production is touched.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import BookLookup
from app.services.cover_import.title_match import norm_text, title_tokens

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "book_covers"
OUT = ROOT / "docs" / ".book-covers-folder-rank.json"
SUMMARY = ROOT / "docs" / ".book-covers-rank-summary.txt"
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}


async def main() -> int:
    async with httpx.AsyncClient(timeout=120) as client:
        books = await BookLookup(client).all_books()

    index = []
    for book in books:
        index.append(
            {
                "book": book,
                "tokens": title_tokens(book.get("title")),
                "norm": norm_text(book.get("title")),
            }
        )

    files = sorted(p for p in FOLDER.iterdir() if p.suffix.lower() in IMAGE_EXT)
    report = []
    for path in files:
        stem = re.sub(r"[_]+", " ", path.stem)
        want = title_tokens(stem)
        full, partial = [], []
        for item in index:
            overlap = len(want & item["tokens"])
            missing = want - item["tokens"]
            score = overlap / len(want) if want else 0.0
            row = {
                "score": round(score, 3),
                "missing": sorted(missing),
                "id": item["book"]["id"],
                "sku": (item["book"].get("metadata") or {}).get("sku"),
                "title": item["book"].get("title"),
                "author": item["book"].get("author"),
                "isbn": item["book"].get("isbn"),
                "isbn13": item["book"].get("isbn13"),
                "cover_source": item["book"].get("cover_source"),
                "cover_image_url": item["book"].get("cover_image_url"),
            }
            if not missing:
                full.append(row)
            elif score >= 0.6:
                partial.append(row)
        full.sort(key=lambda r: len(str(r["title"])))
        partial.sort(key=lambda r: -r["score"])
        report.append({"file": path.name, "tokens": sorted(want), "full": full, "partial": partial[:4]})

    OUT.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")

    lines: list[str] = []
    for entry in report:
        lines.append(entry["file"])
        if not entry["full"]:
            lines.append("   -- no row contains every word --")
        for row in entry["full"]:
            lines.append(
                f"   FULL {row['id']} sku={row['sku']} {str(row['title'])[:90]} | "
                f"{row['author']} | {row['isbn']}/{row['isbn13']} | src={row['cover_source']}"
            )
        for row in entry["partial"][:2]:
            lines.append(
                f"   part {row['score']:.2f} {row['id']} {str(row['title'])[:80]} missing={row['missing']}"
            )
        lines.append("")
    SUMMARY.write_text("\n".join(lines), encoding="utf-8")
    print(f"{len(report)} images -> {SUMMARY}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
