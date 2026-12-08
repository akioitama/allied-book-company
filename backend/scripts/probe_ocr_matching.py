"""Phase 2 (diagnostic): how well does the OCR text retrieve catalogue books?

    cd backend
    .venv\\Scripts\\python.exe -m scripts.probe_ocr_matching

Read-only. Loads the OCR results and every production title/author, then reports
for each image which catalogue rows its words retrieve, so the matching rules
can be tuned on real data before anything is written.

Writes nothing except `docs/.client-image-candidates.json`.
"""

from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
import asyncio

from app.services.cover_import.store import Store
from app.services.cover_import.title_match import TITLE_STOPWORDS, norm_text

ROOT = Path(__file__).resolve().parents[2]
OCR = ROOT / "docs" / ".client-image-ocr.json"
OUT = ROOT / "docs" / ".client-image-candidates.json"

# Words that appear on covers but say nothing about which book it is.
COVER_NOISE = {
    "EDITION", "ED", "INTERNATIONAL", "STUDENT", "SOUTH", "ASIAN", "ASIA", "PAKISTAN",
    "INDIA", "INDIAN", "LOW", "PRICE", "PRICES", "FREE", "WITH", "ONLINE", "ACCESS",
    "RESOURCES", "COMPLIMENTARY", "EBOOK", "E", "BOOK", "CD", "DVD", "ROM", "TEXTBOOK",
    "RESTRICTED", "NOT", "AUTHORIZED", "SALE", "THIS", "IS", "AND", "OF", "THE", "FOR",
    "TO", "IN", "ON", "A", "AN", "OR", "BY", "NEW", "REVISED", "SERIES", "VOL", "VOLUME",
    "PUBLISHERS", "PUBLISHER", "PVT", "LTD", "PRESS", "ORIGINAL", "PHOTOCOPY", "COPY",
    "COLOUR", "COLOR", "FULL", "PART", "SET", "MULTICOLOUR", "ILLUSTRATED", "GLOBAL",
    "EVOLVE", "ELSEVIER", "COM", "WWW", "ISBN",
}


def tokens(text: str) -> list[str]:
    return [t for t in norm_text(text).split() if t]


def content_tokens(text: str) -> set[str]:
    return {t for t in tokens(text) if t not in TITLE_STOPWORDS and t not in COVER_NOISE and len(t) > 2}


async def load_books() -> list[dict]:
    async with httpx.AsyncClient(timeout=120, headers={"User-Agent": "AlliedBookCoCoverAudit/1.0"}) as c:
        store = Store(c)
        rows: list[dict] = []
        offset = 0
        while True:
            page = await store.select(
                "books",
                {"select": "id,title,author,isbn,isbn13,metadata,cover_source",
                 "order": "id", "limit": "1000", "offset": str(offset)},
            )
            rows.extend(page)
            if len(page) < 1000:
                break
            offset += len(page)
    return rows


def main() -> int:
    ocr = json.loads(OCR.read_text(encoding="utf-8"))["images"]
    books = asyncio.run(load_books())
    print(f"books: {len(books)}  images: {len(ocr)}")

    # Inverted index over title+author content words.
    index: dict[str, set[int]] = collections.defaultdict(set)
    for position, book in enumerate(books):
        for token in content_tokens(f"{book.get('title') or ''} {book.get('author') or ''}"):
            index[token].add(position)

    report = {}
    for name, record in ocr.items():
        text = " ".join(line["text"] for line in record["lines"])
        wanted = content_tokens(text)
        counts: collections.Counter = collections.Counter()
        for token in wanted:
            for position in index.get(token, ()):
                counts[position] += 1
        top = sorted(counts.items(), key=lambda kv: -kv[1])[:5]
        report[name] = {
            "ocr_tokens": sorted(wanted),
            "candidates": [
                {
                    "book_id": books[pos]["id"],
                    "title": books[pos].get("title"),
                    "author": books[pos].get("author"),
                    "shared": count,
                    "coverage": round(count / max(1, len(wanted)), 3),
                }
                for pos, count in top
            ],
        }

    OUT.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    for name in list(report)[:10]:
        entry = report[name]
        print(f"\n{name[-22:]}  tokens={len(entry['ocr_tokens'])}")
        for cand in entry["candidates"][:3]:
            print(f"   {cand['shared']:2d} {cand['coverage']:.2f}  {str(cand['title'])[:62]}")
    print(f"\nwritten: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
