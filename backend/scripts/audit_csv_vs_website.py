"""Two-way read-only audit: stock CSV vs production `books`.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.audit_csv_vs_website --csv "<path>"

Writes four artefacts into docs/. Never writes to Supabase.

Matching rules (identical in both directions):
  1. Valid ISBN, normalised to ISBN-13 with a checksum test  -> confirmed match
  2. Title+author, only when the ISBN is missing/invalid on one side
  3. Different valid ISBNs are never the same book
  4. More than one candidate -> ambiguous, never "confirmed missing"
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from scripts.compare_stock_csv import (  # noqa: E402
    normalise_isbn,
    norm_author,
    norm_text,
    title_author_key,
)

DOCS = Path(__file__).resolve().parents[2] / "docs"

MATCHED_ISBN = "matched_isbn"
MATCHED_TITLE = "matched_title_author"
MISSING = "missing"
AMBIGUOUS = "ambiguous"


@dataclass
class CsvBook:
    key: str
    isbn: str
    isbn_status: str
    isbn_raw: str
    title: str
    author: str
    publisher: str
    rows: list[int] = field(default_factory=list)
    categories: set[str] = field(default_factory=set)
    subjects: set[str] = field(default_factory=set)
    codes: set[str] = field(default_factory=set)


@dataclass
class WebBook:
    id: str
    slug: str
    title: str
    author: str
    isbn: str
    isbn13: str
    publisher: str
    category_id: str
    category_name: str
    status: str = ""
    matched_row: Optional[int] = None
    detail: str = ""
    candidates: list[str] = field(default_factory=list)


def load_csv(path: Path) -> tuple[list[CsvBook], dict[str, Any]]:
    """Collapse CSV rows into distinct books, keeping every row number."""
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))

    blank = 0
    by_key: dict[str, CsvBook] = {}
    for line_no, r in enumerate(rows, start=2):
        title = (r.get("TITLE") or "").strip()
        isbn_raw = (r.get("ISBN") or "").strip()
        if not title and not isbn_raw:
            blank += 1
            continue
        isbn, status = normalise_isbn(isbn_raw)
        valid = status in ("isbn13", "isbn10")
        key = isbn if valid else f"T:{title_author_key(title, r.get('AUTHOR'))}"
        book = by_key.get(key)
        if book is None:
            book = CsvBook(
                key=key,
                isbn=isbn if valid else "",
                isbn_status=status,
                isbn_raw=isbn_raw,
                title=title,
                author=(r.get("AUTHOR") or "").strip(),
                publisher=(r.get("PUBLISHERS") or "").strip(),
            )
            by_key[key] = book
        book.rows.append(line_no)
        book.categories.add((r.get("CATEGORY") or "").strip())
        book.subjects.add((r.get("SUBJECT") or "").strip())
        book.codes.add((r.get("CODE") or "").strip())

    meta = {
        "raw_rows": len(rows),
        "blank_rows": blank,
        "distinct_books": len(by_key),
    }
    return list(by_key.values()), meta


def fetch_web_books() -> list[WebBook]:
    """Every production book, paged to exhaustion (read-only)."""
    from supabase import create_client

    client = create_client(settings.supabase_url, settings.supabase_service_role_key)
    cats = {
        c["id"]: c["name"]
        for c in client.table("categories").select("id,name").limit(1000).execute().data
    }
    out: list[WebBook] = []
    page = 0
    while True:
        batch = (
            client.table("books")
            .select("id,slug,title,author,isbn,isbn13,metadata,category_id")
            .order("id")
            .range(page * 1000, page * 1000 + 999)
            .execute()
            .data
        )
        for r in batch:
            meta = r.get("metadata") or {}
            out.append(
                WebBook(
                    id=r["id"],
                    slug=r.get("slug") or "",
                    title=r.get("title") or "",
                    author=r.get("author") or "",
                    isbn=(r.get("isbn") or "").strip(),
                    isbn13=(r.get("isbn13") or "").strip(),
                    publisher=(meta.get("publisher") or "").strip(),
                    category_id=r.get("category_id") or "",
                    category_name=cats.get(r.get("category_id"), ""),
                )
            )
        if len(batch) < 1000:
            break
        page += 1
    return out


def web_variants(book: WebBook) -> list[str]:
    """Normalised ISBN-13 keys this website book can be matched on."""
    seen: list[str] = []
    for raw in (book.isbn13, book.isbn):
        norm, status = normalise_isbn(raw)
        if norm and status in ("isbn13", "isbn10") and norm not in seen:
            seen.append(norm)
    return seen


def compare(csv_books: list[CsvBook], web_books: list[WebBook]) -> dict[str, Any]:
    csv_by_isbn = {b.isbn: b for b in csv_books if b.isbn}

    web_by_isbn: dict[str, list[WebBook]] = defaultdict(list)
    for b in web_books:
        for v in web_variants(b):
            web_by_isbn[v].append(b)

    # ---------- CSV -> website ----------
    csv_missing: list[CsvBook] = []
    csv_ambiguous: list[dict[str, Any]] = []
    matched_csv_keys: set[str] = set()

    for book in csv_books:
        hits = web_by_isbn.get(book.isbn, []) if book.isbn else []
        if len(hits) == 1:
            book.status = MATCHED_ISBN
            matched_csv_keys.add(book.key)
            continue
        if len(hits) > 1:
            csv_ambiguous.append({
                "side": "csv",
                "csv_rows": ";".join(map(str, book.rows)),
                "isbn": book.isbn_raw,
                "title": book.title,
                "author": book.author,
                "reason": f"{len(hits)} website books share this ISBN",
                "candidates": ";".join(h.slug for h in hits),
            })
            matched_csv_keys.add(book.key)
            continue
        # No ISBN match: try title+author ONLY when CSV has no valid ISBN.
        if not book.isbn:
            web_title_hits = [
                w for w in web_books
                if title_author_key(w.title, w.author)
                == title_author_key(book.title, book.author)
                and not web_variants(w)
            ]
            if len(web_title_hits) == 1:
                book.status = MATCHED_TITLE
                matched_csv_keys.add(book.key)
            elif len(web_title_hits) > 1:
                csv_ambiguous.append({
                    "side": "csv",
                    "csv_rows": ";".join(map(str, book.rows)),
                    "isbn": book.isbn_raw or "(none)",
                    "title": book.title,
                    "author": book.author,
                    "reason": f"{len(web_title_hits)} website books match title+author",
                    "candidates": ";".join(w.slug for w in web_title_hits[:5]),
                })
                matched_csv_keys.add(book.key)
            else:
                book.status = MISSING
                csv_missing.append(book)
        else:
            book.status = MISSING
            csv_missing.append(book)

    # ---------- website -> CSV ----------
    csv_title_index: dict[str, list[CsvBook]] = defaultdict(list)
    for b in csv_books:
        csv_title_index[title_author_key(b.title, b.author)].append(b)

    web_missing: list[WebBook] = []
    web_ambiguous: list[dict[str, Any]] = []
    web_matched = 0

    for wb in web_books:
        variants = web_variants(wb)
        hit = None
        for v in variants:
            if v in csv_by_isbn:
                hit = csv_by_isbn[v]
                break
        if hit is not None:
            wb.status = MATCHED_ISBN
            wb.matched_row = hit.rows[0] if hit.rows else None
            web_matched += 1
            continue
        if variants:
            # Has a valid ISBN that is not in the CSV -> not in stock.
            wb.status = MISSING
            wb.detail = "website ISBN not present in CSV"
            web_missing.append(wb)
            continue
        cands = csv_title_index.get(title_author_key(wb.title, wb.author), [])
        if len(cands) == 1:
            wb.status = MATCHED_TITLE
            wb.matched_row = cands[0].rows[0]
            web_matched += 1
        elif len(cands) > 1:
            web_ambiguous.append({
                "side": "website",
                "book_id": wb.id,
                "slug": wb.slug,
                "isbn": wb.isbn or "(none)",
                "title": wb.title,
                "author": wb.author,
                "reason": f"{len(cands)} CSV books match title+author",
                "candidates": ";".join(
                    f"row {c.rows[0]}" for c in cands[:5]
                ),
            })
            web_matched += 1
        else:
            wb.status = MISSING
            wb.detail = "no ISBN and no title+author match in CSV"
            web_missing.append(wb)

    # ---------- duplicates ----------
    csv_dup = Counter(r for b in csv_books if b.isbn for r in [b.isbn])
    csv_dup_detail = {
        k: v for k, v in csv_dup.items() if v > 1
    }
    # A duplicate ISBN in the CSV shows up as several rows on one CsvBook.
    csv_dup_rows = {
        b.isbn: len(b.rows) for b in csv_books if b.isbn and len(b.rows) > 1
    }
    web_dup = {k: len(v) for k, v in web_by_isbn.items() if len(v) > 1}

    return {
        "csv_missing": csv_missing,
        "csv_ambiguous": csv_ambiguous,
        "web_missing": web_missing,
        "web_ambiguous": web_ambiguous,
        "csv_matched": len(matched_csv_keys),
        "web_matched": web_matched,
        "csv_dup_rows": csv_dup_rows,
        "web_dup": web_dup,
    }


def write_outputs(result: dict[str, Any], meta: dict[str, Any], web_count: int) -> None:
    DOCS.mkdir(parents=True, exist_ok=True)

    # 1) CSV books missing from the website
    with (DOCS / "csv-books-missing-from-website.csv").open(
        "w", encoding="utf-8", newline=""
    ) as h:
        w = csv.writer(h)
        w.writerow(["csv_rows", "isbn", "isbn_status", "title", "author",
                    "publisher", "categories", "subjects", "codes"])
        for b in sorted(result["csv_missing"], key=lambda x: x.rows[0]):
            w.writerow([
                ";".join(map(str, b.rows)), b.isbn_raw, b.isbn_status, b.title,
                b.author, b.publisher,
                ";".join(sorted(c for c in b.categories if c)),
                ";".join(sorted(s for s in b.subjects if s)),
                ";".join(sorted(c for c in b.codes if c)),
            ])

    # 2) Website books missing from the CSV
    with (DOCS / "website-books-missing-from-csv.csv").open(
        "w", encoding="utf-8", newline=""
    ) as h:
        w = csv.writer(h)
        w.writerow(["book_id", "isbn", "isbn13", "title", "author", "publisher",
                    "category", "slug", "reason"])
        for b in result["web_missing"]:
            w.writerow([b.id, b.isbn, b.isbn13, b.title, b.author, b.publisher,
                        b.category_name, b.slug, b.detail])

    # 3) Ambiguous matches (both directions)
    with (DOCS / "csv-website-ambiguous-matches.csv").open(
        "w", encoding="utf-8", newline=""
    ) as h:
        w = csv.writer(h)
        w.writerow(["side", "csv_rows_or_book_id", "isbn", "title", "author",
                    "reason", "candidates"])
        for a in result["csv_ambiguous"]:
            w.writerow(["csv", a["csv_rows"], a["isbn"], a["title"],
                        a["author"], a["reason"], a["candidates"]])
        for a in result["web_ambiguous"]:
            w.writerow(["website", a["book_id"], a["isbn"], a["title"],
                        a["author"], a["reason"], a["candidates"]])

    summary = {
        "csv_raw_rows": meta["raw_rows"],
        "csv_blank_rows": meta["blank_rows"],
        "csv_distinct_books": meta["distinct_books"],
        "web_total_books": web_count,
        "csv_matched": result["csv_matched"],
        "web_matched": result["web_matched"],
        "csv_missing": len(result["csv_missing"]),
        "web_missing": len(result["web_missing"]),
        "csv_ambiguous": len(result["csv_ambiguous"]),
        "web_ambiguous": len(result["web_ambiguous"]),
        "csv_duplicate_isbns": len(result["csv_dup_rows"]),
        "csv_duplicate_extra_rows": sum(
            n - 1 for n in result["csv_dup_rows"].values()
        ),
        "web_duplicate_isbns": len(result["web_dup"]),
    }
    (DOCS / ".csv-website-audit.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    for k, v in summary.items():
        print(f"{k:26s} {v}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", required=True)
    args = parser.parse_args()

    csv_books, meta = load_csv(Path(args.csv))
    print(f"CSV rows: {meta['raw_rows']}  blank: {meta['blank_rows']}  "
          f"distinct: {meta['distinct_books']}")

    web_books = fetch_web_books()
    print(f"website books: {len(web_books)}")

    result = compare(csv_books, web_books)
    write_outputs(result, meta, len(web_books))


if __name__ == "__main__":
    main()


