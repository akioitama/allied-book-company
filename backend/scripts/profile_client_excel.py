"""Read-only profile of the client's cover-update sheet (Step 1 of the task).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.profile_client_excel --xlsx "<path>" \
        --out ..\\docs\\.client-excel-profile.json

Reads the workbook, normalises ISBNs/CODEs, classifies every WEB LINK (direct
image / product page / internal storefront page / no link) and matches each row
to the production `books` table **by ISBN first** (CODE and title are the
secondary checks). Nothing is written to `books`, nothing is uploaded.

Outputs one JSON file with a per-row record plus a summary, so the later steps
(Amazon exclusions, link validation, apply) work from a stable, reviewable plan.
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import json
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Iterable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import Store
from app.services.cover_import.validate import clean_isbn, isbn_checksum_ok

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "docs" / ".client-excel-profile.json"

IMAGE_EXT = re.compile(r"\.(jpe?g|png|webp|gif|bmp|tiff?)(\?|$)", re.I)
IMAGE_HOSTS = {
    "m.media-amazon.com", "images-na.ssl-images-amazon.com", "images-eu.ssl-images-amazon.com",
    "encrypted-tbn0.gstatic.com", "encrypted-tbn1.gstatic.com", "encrypted-tbn2.gstatic.com",
    "encrypted-tbn3.gstatic.com", "cdn.shopify.com", "pictures.abebooks.com",
    "cdn01.sapnaonline.com", "books.google.com", "books.google.com.pk",
    "covers.openlibrary.org", "image.ebooks.com", "d9z6htgewkjtb.cloudfront.net",
}
PRODUCT_HOSTS = {
    "www.amazon.com": "amazon", "www.amazon.co.uk": "amazon", "www.amazon.in": "amazon",
    "www.amazon.ca": "amazon", "www.amazon.de": "amazon", "www.amazon.com.au": "amazon",
    "vanguardbooks.com": "vanguardbooks", "www.vanguardbooks.com": "vanguardbooks",
    "oup.com.pk": "oup", "india.oup.com": "oup", "www.oup.com.pk": "oup",
    "kitaabnow.com": "kitaabnow", "www.kitaabnow.com": "kitaabnow",
    "www.daraz.pk": "daraz", "www.abebooks.com": "abebooks", "princebooks.pk": "princebooks",
    "www.sapnaonline.com": "sapnaonline", "paramountbooks.com.pk": "paramountbooks",
    "libertybooks.com": "libertybooks", "www.libertybooks.com": "libertybooks",
    "pakbook.com": "pakbook", "motilalbooks.com": "motilalbooks",
    "www.exoticindiaart.com": "exoticindiaart", "www.pearson.com": "pearson",
    "readersend.com": "readersend", "pustakkosh.com": "pustakkosh",
    "live.jeyaagency.com": "jeyaagency", "katib.pk": "katib",
    "www.mypustak.com": "mypustak", "ejaypee.com": "ejaypee", "bookstation.in": "bookstation",
    "www.jaypeedigital.com": "jaypeedigital", "capitalbookco.com": "capitalbookco",
    "www.ibpbooks.in": "ibpbooks", "www.penguin.co.in": "penguin",
    "multilinebooks.com": "multilinebooks", "urdubook.com": "urdubook",
    "kitabwaadi.com": "kitabwaadi",
}


def classify_link(link: Optional[str]) -> tuple[str, str]:
    """(kind, host). kind: none | internal | amazon_image | image | product."""
    if not link or not str(link).strip():
        return "none", ""
    link = str(link).strip()
    host = urllib.parse.urlsplit(link).netloc.lower()
    if "alliedbook.com" in host:
        return "internal", host
    if host in IMAGE_HOSTS or IMAGE_EXT.search(link):
        return "amazon_image" if "amazon" in host else "image", host
    return "product", host


def as_isbn(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        value = str(int(value)) if value.is_integer() else str(value)
    text = str(value).strip()
    if re.fullmatch(r"\d+\.0", text):
        text = text[:-2]
    return clean_isbn(text) or re.sub(r"[^0-9Xx]", "", text)


def as_code(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip().upper()


def normalise_title(value: Any) -> str:
    if not value:
        return ""
    text = re.sub(r"[^A-Za-z0-9 ]+", " ", str(value).upper())
    return re.sub(r"\s+", " ", text).strip()


def read_sheet(path: Path) -> tuple[list[str], list[dict[str, Any]]]:
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[wb.sheetnames[0]]
    header = [str(c.value or "").strip().upper() for c in ws[1]]
    rows: list[dict[str, Any]] = []
    for index, values in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if not any(v not in (None, "") for v in values):
            continue
        record = {header[i]: values[i] if i < len(values) else None for i in range(len(header))}
        record["_row"] = index
        rows.append(record)
    return header, rows


BOOK_SELECT = (
    "id,slug,title,author,isbn,isbn13,cover_image_url,cover_source,cover_checked_at,"
    "format,publish_year,metadata"
)


async def fetch_books(store: Store) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    offset = 0
    while True:
        page = await store.select(
            "books", {"select": BOOK_SELECT, "order": "id", "limit": "1000", "offset": str(offset)}
        )
        rows.extend(page)
        if len(page) < 1000:
            break
        offset += len(page)
    return rows


def index_books(books: Iterable[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    by_isbn: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for book in books:
        for key in {as_isbn(book.get("isbn")), as_isbn(book.get("isbn13"))}:
            if key and len(key) >= 10:
                by_isbn[key].append(book)
    return by_isbn


def pick_match(
    candidates: list[dict[str, Any]], code: str, title: str
) -> tuple[Optional[dict], str]:
    """Choose the production row for one Excel line. Returns (book, note)."""
    if not candidates:
        return None, "not in production (no book with this ISBN)"
    if len(candidates) == 1:
        sku = as_code((candidates[0].get("metadata") or {}).get("sku"))
        return candidates[0], "isbn" if sku == code else "isbn (CODE differs)"
    by_sku = [c for c in candidates if as_code((c.get("metadata") or {}).get("sku")) == code]
    if len(by_sku) == 1:
        return by_sku[0], "isbn+sku"
    wanted = normalise_title(title)
    by_title = [c for c in candidates if normalise_title(c.get("title")) == wanted]
    if len(by_title) == 1:
        return by_title[0], "isbn+title"
    return None, f"ambiguous: {len(candidates)} production rows share this ISBN"


async def main(args: argparse.Namespace) -> int:
    path = Path(args.xlsx)
    header, rows = read_sheet(path)
    print(f"file           : {path}")
    print(f"columns        : {', '.join(header)}")

    async with httpx.AsyncClient(timeout=60) as client:
        store = Store(client)
        books = await fetch_books(store)
    print(f"production rows: {len(books)}")
    by_isbn = index_books(books)

    records: list[dict[str, Any]] = []
    for row in rows:
        isbn_raw = row.get("ISBN")
        isbn = as_isbn(isbn_raw)
        code = as_code(row.get("CODE"))
        link = str(row.get("WEB LINK")).strip() if row.get("WEB LINK") else ""
        kind, host = classify_link(link)
        title = str(row.get("TITLE") or "").strip()
        candidate_list = by_isbn.get(isbn, []) if isbn else []
        book, match_note = pick_match(candidate_list, code, title)
        records.append(
            {
                "row": row["_row"],
                "code": code,
                "isbn_raw": isbn_raw if not isinstance(isbn_raw, float) else str(isbn_raw),
                "isbn": isbn,
                "isbn_valid": bool(isbn) and isbn_checksum_ok(isbn),
                "title": title,
                "author": str(row.get("AUTHOR") or "").strip(),
                "publisher": str(row.get("PUBLISHERS") or "").strip(),
                "year": row.get("YEAR"),
                "binding": row.get("BINDING"),
                "link": link,
                "link_kind": kind,
                "link_host": host,
                "book_id": (book or {}).get("id"),
                "book_title": (book or {}).get("title"),
                "book_isbn": (book or {}).get("isbn") or (book or {}).get("isbn13"),
                "book_sku": ((book or {}).get("metadata") or {}).get("sku"),
                "book_cover_url": (book or {}).get("cover_image_url"),
                "book_cover_source": (book or {}).get("cover_source"),
                "book_cover_checked_at": (book or {}).get("cover_checked_at"),
                "candidates": len(candidate_list),
                "match_note": match_note,
            }
        )

    with_link = [r for r in records if r["link_kind"] != "none"]
    summary = {
        "file": str(path),
        "columns": header,
        "total_rows": len(records),
        "unique_isbn": len({r["isbn"] for r in records if r["isbn"]}),
        "unique_code": len({r["code"] for r in records if r["code"]}),
        "rows_with_link": len(with_link),
        "rows_without_link": len(records) - len(with_link),
        "rows_internal_link": sum(1 for r in records if r["link_kind"] == "internal"),
        "rows_blank_isbn": sum(1 for r in records if not r["isbn"]),
        "rows_invalid_isbn": sum(1 for r in records if r["isbn"] and not r["isbn_valid"]),
        "rows_matched": sum(1 for r in records if r["book_id"]),
        "rows_not_in_production": sum(1 for r in records if not r["book_id"]),
        "rows_ambiguous": sum(1 for r in records if r["candidates"] > 1 and not r["book_id"]),
        "link_kinds": dict(collections.Counter(r["link_kind"] for r in records)),
        "link_hosts": dict(collections.Counter(r["link_host"] for r in records).most_common()),
        "by_cover_source": dict(
            collections.Counter(r["book_cover_source"] for r in records if r["book_id"])
        ),
    }
    dup = collections.Counter(r["isbn"] for r in records if r["isbn"])
    summary["duplicate_isbns"] = {k: v for k, v in dup.items() if v > 1}
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps({"summary": summary, "rows": records}, indent=1, ensure_ascii=False),
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2)[:7000])
    print(f"\nwritten: {out}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xlsx", default=r"C:\Users\LENOVO\Downloads\allied book co new.xlsx")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    raise SystemExit(asyncio.run(main(parser.parse_args())))
