"""Phase 1 - inspect the supplied workbook and build the processing manifest.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.inspect_excel_web_link_workbook ^
        --xlsx "C:\\Users\\LENOVO\\Downloads\\allied_book_co_new.xlsx"

Read-only: the workbook is opened in memory (`read_only=True`), its sha256 is
recorded before and verified after, and nothing is ever written back to it.

Outputs (in `docs/`):

    .excel-web-link-manifest.json      one record per Excel row + the summary
    .excel-web-link-manifest.csv       the same rows as a spreadsheet-friendly CSV

Each manifest row carries the Excel line number, every column of the sheet, the
normalised ISBN/CODE, the ISBN checksum result and the WEB LINK classification
(direct image / product page / our own storefront / blank).
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import csv
import hashlib
import json
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.cover_import.validate import (  # noqa: E402
    clean_code,
    clean_isbn,
    isbn_checksum_ok,
)

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
MANIFEST = DOCS / ".excel-web-link-manifest.json"
MANIFEST_CSV = DOCS / ".excel-web-link-manifest.csv"

# The columns this task reads from the sheet; a row is only processable when all
# seven exist as headers.
WANTED = ("CODE", "ISBN", "TITLE", "AUTHOR", "PUBLISHERS", "YEAR", "WEB LINK")

IMAGE_EXT = re.compile(r"\.(jpe?g|png|webp|gif|bmp|tiff?)(\?|$)", re.I)
IMAGE_HOSTS = {
    "m.media-amazon.com", "images-na.ssl-images-amazon.com",
    "images-eu.ssl-images-amazon.com", "encrypted-tbn0.gstatic.com",
    "encrypted-tbn1.gstatic.com", "encrypted-tbn2.gstatic.com",
    "encrypted-tbn3.gstatic.com", "cdn.shopify.com", "pictures.abebooks.com",
    "cdn01.sapnaonline.com", "books.google.com", "books.google.com.pk",
    "covers.openlibrary.org", "image.ebooks.com", "d9z6htgewkjtb.cloudfront.net",
}


def as_text(value: Any) -> str:
    """Cell -> text, repairing the float tails Excel leaves on long numbers."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else repr(value)
    return str(value).strip()


def as_isbn(value: Any) -> str:
    text = as_text(value)
    text = re.sub(r"\d+(\.\d+)?[eE]\+?\d+", lambda m: f"{float(m.group(0)):.0f}", text)
    return clean_isbn(text) or re.sub(r"[^0-9Xx]", "", text).upper()


def classify_link(link: str) -> tuple[str, str]:
    """(kind, host): none | internal | image | amazon_image | product."""
    if not link.strip():
        return "none", ""
    host = urllib.parse.urlsplit(link).netloc.lower()
    if "alliedbook.com" in host:
        return "internal", host
    if host in IMAGE_HOSTS or IMAGE_EXT.search(link):
        return ("amazon_image" if "amazon" in host else "image"), host
    return "product", host


def read_rows(path: Path) -> tuple[list[str], list[tuple[int, dict[str, str]]]]:
    """(headers, [(excel_line_number, {header: text})]) for every non-empty row."""
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    headers: list[str] = []
    rows: list[tuple[int, dict[str, str]]] = []
    for index, values in enumerate(ws.iter_rows(values_only=True), start=1):
        cells = [as_text(v) for v in values]
        if index == 1:
            headers = [re.sub(r"\s+", " ", c.replace("\ufeff", "").strip()).upper() for c in cells]
            continue
        if not any(cells):
            continue
        record = {
            (headers[j] if j < len(headers) else f"FIELD{j}"): (cells[j] if j < len(cells) else "")
            for j in range(max(len(cells), len(headers)))
        }
        rows.append((index, record))
    wb.close()
    return headers, rows


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_manifest(path: Path) -> dict[str, Any]:
    before = sha256_of(path)
    headers, rows = read_rows(path)
    missing = [h for h in WANTED if h not in headers]
    if missing:
        raise SystemExit(f"workbook is missing the columns: {', '.join(missing)}")

    records: list[dict[str, Any]] = []
    for line, row in rows:
        isbn = as_isbn(row.get("ISBN"))
        link = (row.get("WEB LINK") or "").strip()
        kind, host = classify_link(link)
        records.append(
            {
                "row": line,
                "code": clean_code(row.get("CODE")) or "",
                "isbn": isbn,
                "isbn_raw": as_text(row.get("ISBN")),
                "isbn_valid": bool(isbn) and isbn_checksum_ok(isbn),
                "title": (row.get("TITLE") or "").strip(),
                "author": (row.get("AUTHOR") or "").strip(),
                "publisher": (row.get("PUBLISHERS") or "").strip(),
                "year": as_text(row.get("YEAR")),
                "link": link,
                "link_kind": kind,
                "link_host": host,
                "excel": {h: row.get(h, "") for h in headers},
            }
        )

    after = sha256_of(path)
    if before != after:
        raise SystemExit("the workbook changed while it was being read - aborting")

    isbns = [r["isbn"] for r in records if r["isbn"]]
    codes = [r["code"] for r in records if r["code"]]
    summary = {
        "file": str(path),
        "file_sha256": before,
        "sheet": "allied book",
        "columns_read": list(WANTED),
        "all_columns": headers,
        "total_rows": len(records),
        "rows_with_title": sum(1 for r in records if r["title"]),
        "unique_books": len({r["isbn"] or r["code"] or f"row{r['row']}" for r in records if r["title"]}),
        "unique_isbn": len(set(isbns)),
        "unique_code": len(set(codes)),
        "rows_with_valid_link": sum(1 for r in records if r["link_kind"] != "none"),
        "rows_blank_link": sum(1 for r in records if r["link_kind"] == "none"),
        "rows_blank_isbn": sum(1 for r in records if not r["isbn"]),
        "rows_invalid_isbn": sum(1 for r in records if r["isbn"] and not r["isbn_valid"]),
        "duplicate_isbns": {k: v for k, v in collections.Counter(isbns).items() if v > 1},
        "duplicate_codes": {k: v for k, v in collections.Counter(codes).items() if v > 1},
        "link_kinds": dict(collections.Counter(r["link_kind"] for r in records)),
        "link_hosts": dict(collections.Counter(r["link_host"] for r in records).most_common()),
    }
    return {"summary": summary, "rows": records}


CSV_COLUMNS = (
    "row", "code", "isbn", "isbn_valid", "title", "author", "publisher", "year",
    "web_link", "link_kind", "link_host", "catalogue_state", "book_id", "book_sku",
    "match_note", "protected",
)


def write_manifest(payload: dict[str, Any]) -> None:
    DOCS.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    with MANIFEST_CSV.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_COLUMNS)
        for row in payload["rows"]:
            writer.writerow(
                [
                    row["row"], row["code"], row["isbn"], row["isbn_valid"], row["title"],
                    row["author"], row["publisher"], row["year"], row["link"],
                    row["link_kind"], row["link_host"], row.get("catalogue_state", ""),
                    row.get("book_id") or "", row.get("book_sku") or "",
                    row.get("match_note", ""), row.get("protected", ""),
                ]
            )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xlsx", required=True, help="the supplied workbook")
    parser.add_argument("--resolve", action="store_true",
                        help="resolve every row's ISBN/CODE against live production")
    args = parser.parse_args()
    if args.resolve:
        return asyncio.run(resolve_production(Path(args.xlsx)))
    return inspect_only(Path(args.xlsx))


async def resolve_production(path: Path) -> int:
    """Match every row to its production `books` record (ISBN first, then CODE)."""
    import httpx

    from app.services.cover_import.store import BookLookup

    payload = build_manifest(path)
    async with httpx.AsyncClient(timeout=120) as client:
        lookup = BookLookup(client)
        books = await lookup.all_books()
        by_isbn, by_sku = lookup.index(books)
        for row in payload["rows"]:
            book, how, note = lookup.resolve(by_isbn, by_sku, row["isbn"], row["code"], row["title"])
            metadata = (book or {}).get("metadata") if isinstance((book or {}).get("metadata"), dict) else {}
            row.update(
                book_id=(book or {}).get("id"),
                book_title=(book or {}).get("title"),
                book_isbn=(book or {}).get("isbn") or (book or {}).get("isbn13"),
                book_sku=(metadata or {}).get("sku"),
                book_cover_url=(book or {}).get("cover_image_url"),
                book_cover_source=(book or {}).get("cover_source"),
                catalogue_state=("resolved" if book else "not_in_production"),
                matched_by=how,
                match_note=note,
            )
    summary = payload["summary"]
    summary.update(
        production_books=len(books),
        rows_resolved=sum(1 for r in payload["rows"] if r.get("book_id")),
        rows_not_in_production=sum(1 for r in payload["rows"] if not r.get("book_id")),
        resolved_by=dict(collections.Counter(r.get("matched_by") or "none" for r in payload["rows"])),
        production_cover_sources=dict(
            collections.Counter(r.get("book_cover_source") or "(null)"
                                for r in payload["rows"] if r.get("book_id"))
        ),
    )
    write_manifest(payload)
    for key in ("production_books", "rows_resolved", "rows_not_in_production", "resolved_by",
                "production_cover_sources"):
        print(f"{key:26s}: {summary[key]}")
    print(f"written: {MANIFEST}")
    return 0


def inspect_only(path: Path) -> int:
    payload = build_manifest(path)
    write_manifest(payload)
    summary = payload["summary"]
    for key in (
        "file", "file_sha256", "total_rows", "rows_with_title", "unique_books", "unique_isbn",
        "unique_code", "rows_with_valid_link", "rows_blank_link", "rows_blank_isbn",
        "rows_invalid_isbn",
    ):
        print(f"{key:22s}: {summary[key]}")
    print(f"{'duplicate_isbns':22s}: {summary['duplicate_isbns'] or 'none'}")
    print(f"{'duplicate_codes':22s}: {summary['duplicate_codes'] or 'none'}")
    print(f"{'link_kinds':22s}: {summary['link_kinds']}")
    print(f"written: {MANIFEST}")
    print(f"written: {MANIFEST_CSV}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
