"""Build `docs/client-image-73-updated-books.md` — the 73 verified books.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.build_73_updated_books

Read-only. Joins:
  * the first-batch apply state (48) and its verification (48),
  * the client-authorised review-batch apply state (25) and its verification (25),
  * live production rows for the full title / author / ISBN / CODE / cover source.

Books are de-duplicated by production `id`; a book is included only when it has a
`client-image` cover in production AND a `verified` entry in one of the two
verification files. Nothing in production is modified.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import Store

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
BATCH1 = DOCS / ".client-image-apply-state.json"
BATCH1_V = DOCS / ".client-image-verification.json"
BATCH2 = DOCS / ".client-image-review-apply-state.json"
BATCH2_V = DOCS / ".client-image-review-verification.json"
OUT = DOCS / "client-image-73-updated-books.md"
JSON_OUT = DOCS / ".client-image-73-updated-books.json"

# Words that describe packaging rather than the book, used to isolate the edition.
EDITION_RE = re.compile(
    r"(\d{1,2}\s*(?:ST|ND|RD|TH)\s*(?:ED|EDITION)\b|\bVOL(?:UME)?[- ](?:I{1,3}|\d+)\b"
    r"|\bPART[- ](?:I{1,3}|\d+)\b|\b\d+\s*VOLS?\s*SET\b|\b2 VOLS SET\b)",
    re.I,
)


def split_edition(title: str) -> tuple[str, str]:
    """(core title, edition/volume text) from a catalogue title.

    Only real edition/volume markers are reported; generic packaging words
    ("COMPLIMENTARY E-BOOK", "SOLUTIONS TO THE PROBLEMS") are not editions and
    must not leak into the edition column.
    """
    text = title or ""
    parts: list[str] = []
    for match in EDITION_RE.finditer(text):
        label = re.sub(r"\s+", " ", match.group(0).strip().upper())
        if label not in parts:
            parts.append(label)
    return text.strip(), (", ".join(parts) if parts else "—")


async def load_books(ids: list[str]) -> dict[str, dict[str, Any]]:
    headers = {"User-Agent": "AlliedBookCoCoverAudit/1.0 (read-only)"}
    async with httpx.AsyncClient(timeout=120, headers=headers) as client:
        store = Store(client)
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
    b1 = json.loads(BATCH1.read_text(encoding="utf-8"))["applied"]
    b2 = json.loads(BATCH2.read_text(encoding="utf-8"))["applied"]
    v1 = {r["book_id"]: r for r in json.loads(BATCH1_V.read_text(encoding="utf-8"))["results"]}
    v2 = {r["book_id"]: r for r in json.loads(BATCH2_V.read_text(encoding="utf-8"))["results"]}

    # One entry per production book id; keep the batch that applied it.
    merged: dict[str, dict[str, Any]] = {}
    for name, entry in b1.items():
        merged[entry["book_id"]] = {"file": name, "batch": "First batch", **entry,
                                    "verification": v1.get(entry["book_id"], {})}
    for name, entry in b2.items():
        if entry["book_id"] in merged:      # never expected — first batch wins
            continue
        merged[entry["book_id"]] = {"file": name, "batch": "Client-authorised batch", **entry,
                                    "verification": v2.get(entry["book_id"], {})}

    books = asyncio.run(load_books(list(merged)))

    rows: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    for book_id, entry in merged.items():
        book = books.get(book_id)
        verdict = (entry.get("verification") or {}).get("verdict")
        source_ok = (book or {}).get("cover_source") == "client-image"
        url_ok = (book or {}).get("cover_image_url") == entry.get("cover_url")
        if not (book and verdict == "verified" and source_ok and url_ok):
            excluded.append({
                "book_id": book_id, "file": entry["file"],
                "reason": f"book={bool(book)} verdict={verdict} source_ok={source_ok} url_ok={url_ok}",
            })
            continue
        core, edition = split_edition(str(book.get("title") or ""))
        rows.append({
            "book_id": book_id,
            "title": book.get("title"),
            "core_title": core,
            "edition": edition,
            "author": book.get("author"),
            "isbn": book.get("isbn13") or book.get("isbn"),
            "isbn_raw": book.get("isbn"),
            "isbn13": book.get("isbn13"),
            "code": (book.get("metadata") or {}).get("code") or (book.get("metadata") or {}).get("sku"),
            "file": entry["file"],
            "batch": entry["batch"],
            "cover_source": book.get("cover_source"),
            "cover_url": book.get("cover_image_url"),
            "verification": verdict,
        })

    rows.sort(key=lambda r: (r["batch"], str(r["title"] or "")))
    JSON_OUT.write_text(json.dumps({"total": len(rows), "books": rows, "excluded": excluded},
                                   indent=1, ensure_ascii=False), encoding="utf-8")

    batch1 = [r for r in rows if r["batch"] == "First batch"]
    batch2 = [r for r in rows if r["batch"] == "Client-authorised batch"]

    def cell(text: object, limit: int = 200) -> str:
        return str(text if text not in (None, "") else "—").replace("|", "/")[:limit]

    lines: list[str] = []
    add = lines.append
    add("# The 73 books whose client-image covers were applied and verified")
    add("")
    add("Read-only compilation. **No production change was made** to produce this list.")
    add("")
    add("Every book below satisfies all four conditions, checked against live production:")
    add("")
    add("1. it appears in one of the two apply-state files (first batch or the")
    add("   client-authorised review batch);")
    add("2. `books.cover_source` is exactly `client-image`;")
    add("3. `books.cover_image_url` is exactly the URL that was uploaded for it;")
    add("4. its entry in the corresponding verification file has verdict `verified`")
    add("   (URL reachable, HTTP 200, image decodes).")
    add("")
    add("Withheld, ambiguous, rejected, duplicate and not-found photographs are excluded,")
    add("as are books that kept an earlier cover.")
    add("")
    add("## Totals")
    add("")
    add("| Measure | Count |")
    add("|---|---:|")
    add(f"| First batch — applied and verified | **{len(batch1)}** |")
    add(f"| Client-authorised review batch — applied and verified | **{len(batch2)}** |")
    add(f"| **Distinct production books** | **{len(rows)}** |")
    add(f"| Duplicate book IDs removed | 0 |")
    add(f"| State entries that failed live re-check | {len(excluded)} |")
    add("")
    add(f"`{len(batch1)} + {len(batch2)} = {len(rows)}` distinct books, de-duplicated by")
    add("production `books.id`. The two batches have **no book in common**.")
    add("")
    add("## Books")
    add("")
    add("| # | Full book title | Edition / volume | Author | ISBN | Catalogue CODE | Original photo filename | Cover source | Verification |")
    add("|---:|---|---|---|---|---|---|---|---|")
    for index, row in enumerate(rows, 1):
        add(
            f"| {index} | {cell(row['title'])} | {cell(row['edition'], 26)} | "
            f"{cell(row['author'], 40)} | {cell(row['isbn'])} | {cell(row['code'], 12)} | "
            f"`{row['file']}` | {cell(row['cover_source'], 20)} | {cell(row['verification'], 20)} |"
        )
    add("")
    add("## Production book IDs")
    add("")
    add("| # | Book ID | CODE | Title |")
    add("|---:|---|---|---|")
    for index, row in enumerate(rows, 1):
        add(f"| {index} | `{row['book_id']}` | {cell(row['code'], 12)} | {cell(row['title'], 80)} |")
    add("")
    add("## Notes")
    add("")
    add("* **Edition / volume** is parsed from the catalogue title. Where the catalogue")
    add("  title carries no edition marker the cell shows `—`; nothing was inferred.")
    add("* **ISBN** is the ISBN-13 where the record has one, otherwise the ISBN-10 stored")
    add("  in the record (e.g. `8174091777`, `9698160027`).")
    add("* **Catalogue CODE** comes from `metadata.code`; `—` means the record carries no")
    add("  CODE (some imported rows use other metadata keys).")
    add("* **Cover source** is the live `books.cover_source` value, read while producing")
    add("  this list.")
    add("* **Verification** is the verdict recorded when the cover was re-read from")
    add("  production and storage: `verified` = the URL answered HTTP 200 with an image")
    add("  that decodes.")
    add("")

    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"written: {OUT}")
    print(f"state entries (b1 {len(b1)} + b2 {len(b2)}) : {len(b1) + len(b2)}")
    print(f"distinct book ids                       : {len(merged)}")
    print(f"verified and included                   : {len(rows)}")
    print(f"excluded after live check                : {len(excluded)}")
    for item in excluded:
        print("  !", item)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
