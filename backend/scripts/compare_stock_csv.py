"""Compare the live `books` catalogue against a stock CSV (READ-ONLY).

Answers one question: which website books are NOT in the stock CSV?

    cd backend
    .venv\\Scripts\\python.exe -m scripts.compare_stock_csv --csv "<path>" --out <dir>

Nothing is deleted or written to Supabase by this script. It only reads the CSV,
pages through `books` (plus the tables a delete would touch), and writes
comparison artefacts into the directory you name.

Matching rules (deliberately conservative — a wrong "missing" verdict would
delete a real book):
  * ISBN is the primary key, normalised to ISBN-13 so an ISBN-10 and ISBN-13 of
    the same book can never look like two different books.
  * Title+author is a *secondary* key, used only when the ISBN is missing on
    either side. Title alone is never accepted.
  * Anything that does not clear the bar is AMBIGUOUS and excluded from deletion.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402

MATCHED_ISBN = "matched_isbn"
MATCHED_TITLE_AUTHOR = "matched_title_author"
MISSING = "missing_from_csv"
AMBIGUOUS = "ambiguous"
PROTECTED = "protected_by_orders"
NO_KEY = "no_usable_key"


def clean_isbn(raw: Optional[str]) -> str:
    """Digits (+X) only, uppercased."""
    if not raw:
        return ""
    return re.sub(r"[^0-9Xx]", "", str(raw)).strip().upper()


def isbn10_valid(isbn: str) -> bool:
    if len(isbn) != 10 or not isbn[:9].isdigit():
        return False
    if not (isbn[9].isdigit() or isbn[9] == "X"):
        return False
    return sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(isbn)) % 11 == 0


def isbn13_valid(isbn: str) -> bool:
    if len(isbn) != 13 or not isbn.isdigit():
        return False
    return sum((1 if i % 2 == 0 else 3) * int(c) for i, c in enumerate(isbn)) % 10 == 0


def isbn10_to_13(isbn10: str) -> Optional[str]:
    if not isbn10_valid(isbn10):
        return None
    core = "978" + isbn10[:9]
    total = sum((1 if i % 2 == 0 else 3) * int(c) for i, c in enumerate(core))
    return core + str((10 - total % 10) % 10)


def isbn13_to_10(isbn13: str) -> Optional[str]:
    if not isbn13_valid(isbn13) or not isbn13.startswith("978"):
        return None
    core = isbn13[3:12]
    check = (11 - sum((10 - i) * int(c) for i, c in enumerate(core)) % 11) % 11
    return core + ("X" if check == 10 else str(check))


def normalise_isbn(raw: Optional[str]) -> tuple[str, str]:
    """Return (isbn13_or_raw, status) where status is isbn13/isbn10/invalid/empty."""
    cleaned = clean_isbn(raw)
    if not cleaned:
        return "", "empty"
    if len(cleaned) == 13 and isbn13_valid(cleaned):
        return cleaned, "isbn13"
    if len(cleaned) == 10 and isbn10_valid(cleaned):
        return isbn10_to_13(cleaned) or cleaned, "isbn10"
    return cleaned, "invalid"


_PUNCT = re.compile(r"[^a-z0-9 ]+")
_SPACE = re.compile(r"\s+")
_EDITION = re.compile(r"\b(\d+)(st|nd|rd|th)\s+(ed|edition)\b")


def norm_text(value: Optional[str]) -> str:
    if not value:
        return ""
    text = unicodedata.normalize("NFKD", str(value))
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = text.replace("&", " and ")
    text = _PUNCT.sub(" ", text)
    text = _EDITION.sub(" ", text)
    return _SPACE.sub(" ", text).strip()


def norm_author(value: Optional[str]) -> str:
    """Leading token — both sources mostly store a bare surname."""
    text = norm_text(value)
    return text.split(" ")[0] if text else ""


def title_author_key(title: Optional[str], author: Optional[str]) -> str:
    return f"{norm_text(title)}|{norm_author(author)}"


@dataclass
class CsvRow:
    line: int
    code: str
    isbn_raw: str
    isbn: str
    isbn_status: str
    title: str
    author: str
    category: str
    subject: str
    publisher: str
    year: str
    binding: str
    qty: str


@dataclass
class BookRow:
    id: str
    slug: str
    title: str
    author: str
    isbn: str
    isbn13: str
    cover_image_url: str
    category_id: str
    price_cents: Any
    stock: Any
    status: str = NO_KEY
    matched_csv_line: Optional[int] = None
    match_detail: str = ""
    reason: str = ""


@dataclass
class Comparison:
    total_books: int = 0
    total_csv_rows: int = 0
    csv_meta_rows: int = 0
    csv_real_rows: int = 0
    matched: list[BookRow] = field(default_factory=list)
    missing: list[BookRow] = field(default_factory=list)
    ambiguous: list[BookRow] = field(default_factory=list)
    protected: list[BookRow] = field(default_factory=list)
    no_key: list[BookRow] = field(default_factory=list)
    csv_duplicate_isbns: dict[str, int] = field(default_factory=dict)
    csv_duplicate_rows: list[dict[str, Any]] = field(default_factory=list)
    db_duplicate_isbns: dict[str, list[str]] = field(default_factory=dict)
    csv_only: list[CsvRow] = field(default_factory=list)
    csv_invalid_isbns: list[CsvRow] = field(default_factory=list)
    csv_blank_isbns: list[CsvRow] = field(default_factory=list)


# Meta/section labels that appear as a "CATEGORY" in the sheet but are not rows.
META_CATEGORIES = {"BOOKS FOR SCHOOL", "ADD SUBJECT", "DUPLICATE SUBJECT"}


def load_csv(path: Path) -> tuple[list[CsvRow], Comparison]:
    comp = Comparison()
    rows: list[CsvRow] = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for line_no, raw in enumerate(reader, start=2):
            comp.total_csv_rows += 1
            get = lambda k: (raw.get(k) or "").strip()  # noqa: E731
            title, isbn_raw = get("TITLE"), get("ISBN")
            category, code = get("CATEGORY"), get("CODE")

            # Completely empty rows are ignored (as are the trailing QTY-only
            # spacer rows the sheet contains).
            if not title and not isbn_raw and not code:
                continue
            # Section headers / stray labels: no title and no ISBN.
            if not title and not isbn_raw:
                if category.upper() in META_CATEGORIES or not category:
                    comp.csv_meta_rows += 1
                    continue
                comp.csv_meta_rows += 1
                continue

            isbn, status = normalise_isbn(isbn_raw)
            row = CsvRow(
                line=line_no,
                code=code,
                isbn_raw=isbn_raw,
                isbn=isbn,
                isbn_status=status,
                title=title,
                author=get("AUTHOR"),
                category=category,
                subject=get("SUBJECT"),
                publisher=get("PUBLISHERS"),
                year=get("YEAR"),
                binding=get("BINDING"),
                qty=get("QTY"),
            )
            rows.append(row)
            if status == "invalid":
                comp.csv_invalid_isbns.append(row)
            elif status == "empty":
                comp.csv_blank_isbns.append(row)

    comp.csv_real_rows = len(rows)
    return rows, comp


BOOK_COLUMNS = (
    "id, slug, title, author, isbn, isbn13, cover_image_url, "
    "category_id, price_cents, stock"
)


def fetch_books() -> list[BookRow]:
    """READ-ONLY: every book row, paged until the catalogue is exhausted."""
    from supabase import create_client

    client = create_client(settings.supabase_url, settings.supabase_service_role_key)
    out: list[BookRow] = []
    page, size = 0, 1000
    while True:
        res = (
            client.table("books")
            .select(BOOK_COLUMNS)
            .order("id")
            .range(page * size, page * size + size - 1)
            .execute()
        )
        batch = res.data or []
        for r in batch:
            out.append(
                BookRow(
                    id=str(r.get("id") or ""),
                    slug=str(r.get("slug") or ""),
                    title=str(r.get("title") or ""),
                    author=str(r.get("author") or ""),
                    isbn=str(r.get("isbn") or ""),
                    isbn13=str(r.get("isbn13") or ""),
                    cover_image_url=str(r.get("cover_image_url") or ""),
                    category_id=str(r.get("category_id") or ""),
                    price_cents=r.get("price_cents"),
                    stock=r.get("stock"),
                )
            )
        if len(batch) < size:
            break
        page += 1
    return out


def fetch_ordered_book_ids() -> set[str]:
    """Book ids referenced by order_items — these must never be deleted."""
    from supabase import create_client

    client = create_client(settings.supabase_url, settings.supabase_service_role_key)
    ids: set[str] = set()
    page, size = 0, 1000
    while True:
        res = (
            client.table("order_items")
            .select("book_id")
            .range(page * size, page * size + size - 1)
            .execute()
        )
        batch = res.data or []
        ids.update(str(r["book_id"]) for r in batch if r.get("book_id"))
        if len(batch) < size:
            break
        page += 1
    return ids


def book_isbn_variants(book: BookRow) -> list[tuple[str, str]]:
    """Every normalised ISBN this website row can be matched on.

    `isbn` and `isbn13` frequently hold the same value, so de-duplicate: a book
    listing the same ISBN twice is one book, not two.
    """
    variants: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw in (book.isbn13, book.isbn):
        norm, status = normalise_isbn(raw)
        if norm and status in ("isbn13", "isbn10") and norm not in seen:
            seen.add(norm)
            variants.append((norm, status))
    return variants


def build_indexes(csv_rows: list[CsvRow]) -> tuple[dict[str, CsvRow], dict[str, list[CsvRow]]]:
    """ISBN-13 -> row, and title|author -> rows (for the secondary key)."""
    by_isbn: dict[str, CsvRow] = {}
    by_title: dict[str, list[CsvRow]] = defaultdict(list)
    for row in csv_rows:
        if row.isbn and row.isbn_status in ("isbn13", "isbn10"):
            by_isbn.setdefault(row.isbn, row)
        key = title_author_key(row.title, row.author)
        if key != "|":
            by_title[key].append(row)
    return by_isbn, by_title


def compare(
    books: list[BookRow],
    csv_rows: list[CsvRow],
    ordered_ids: set[str],
    comp: Comparison,
) -> Comparison:
    by_isbn, by_title = build_indexes(csv_rows)
    comp.total_books = len(books)

    # CSV-side duplicate detection (same ISBN more than once).
    isbn_counts = Counter(
        r.isbn for r in csv_rows if r.isbn and r.isbn_status in ("isbn13", "isbn10")
    )
    comp.csv_duplicate_isbns = {k: v for k, v in isbn_counts.items() if v > 1}
    for isbn, count in comp.csv_duplicate_isbns.items():
        lines = [r.line for r in csv_rows if r.isbn == isbn]
        first = next(r for r in csv_rows if r.isbn == isbn)
        comp.csv_duplicate_rows.append(
            {
                "isbn": isbn,
                "count": count,
                "csv_lines": lines,
                "title": first.title,
                "author": first.author,
            }
        )

    # DB-side duplicate detection (same ISBN on more than one book row).
    db_isbn_map: dict[str, list[str]] = defaultdict(list)
    for b in books:
        for norm, _ in book_isbn_variants(b):
            db_isbn_map[norm].append(b.id)
    comp.db_duplicate_isbns = {k: v for k, v in db_isbn_map.items() if len(v) > 1}

    matched_isbns: set[str] = set()

    for book in books:
        variants = book_isbn_variants(book)

        # 1) Primary key: ISBN.
        hit: Optional[CsvRow] = None
        for norm, _status in variants:
            if norm in by_isbn:
                hit = by_isbn[norm]
                matched_isbns.add(norm)
                break
        if hit is not None:
            book.status = MATCHED_ISBN
            book.matched_csv_line = hit.line
            book.match_detail = f"ISBN {hit.isbn_raw}"
            comp.matched.append(book)
            continue

        # 2) Secondary key: title + author, only when we cannot trust an ISBN.
        #    If the book has a valid ISBN that simply is not in the CSV, that is
        #    a strong "not in stock" signal — do not override it with a fuzzy
        #    title match.
        if not variants:
            key = title_author_key(book.title, book.author)
            candidates = by_title.get(key, [])
            if len(candidates) == 1:
                book.status = MATCHED_TITLE_AUTHOR
                book.matched_csv_line = candidates[0].line
                book.match_detail = "title+author (no valid ISBN on either side)"
                comp.matched.append(book)
                continue
            if len(candidates) > 1:
                book.status = AMBIGUOUS
                book.reason = (
                    f"title+author matches {len(candidates)} CSV rows "
                    f"(lines {', '.join(str(c.line) for c in candidates[:5])})"
                )
                comp.ambiguous.append(book)
                continue

        # 3) Not in the CSV. Decide whether it is safe to remove.
        if not variants and not norm_text(book.title):
            book.status = NO_KEY
            book.reason = "no valid ISBN and no usable title — cannot be verified"
            comp.no_key.append(book)
            continue

        if book.id in ordered_ids:
            book.status = PROTECTED
            book.reason = "referenced by order_items — deleting would break order history"
            comp.protected.append(book)
            continue

        book.status = MISSING
        book.reason = (
            "ISBN present on website but absent from CSV"
            if variants
            else "no ISBN; title+author not found in CSV"
        )
        comp.missing.append(book)

    # CSV rows that never matched a website book.
    db_isbns = set(db_isbn_map.keys())
    db_title_keys = {title_author_key(b.title, b.author) for b in books}
    for row in csv_rows:
        if row.isbn and row.isbn_status in ("isbn13", "isbn10"):
            if row.isbn not in db_isbns:
                comp.csv_only.append(row)
        elif row.isbn and row.isbn_status == "invalid":
            # Invalid ISBN: fall back to title+author before calling it absent.
            if title_author_key(row.title, row.author) not in db_title_keys:
                comp.csv_only.append(row)
        else:
            if title_author_key(row.title, row.author) not in db_title_keys:
                comp.csv_only.append(row)

    return comp


def _book_row_to_csv(book: BookRow) -> dict[str, Any]:
    return {
        "book_id": book.id,
        "slug": book.slug,
        "title": book.title,
        "author": book.author,
        "isbn": book.isbn,
        "isbn13": book.isbn13,
        "cover_image_url": book.cover_image_url,
        "category_id": book.category_id,
        "price_cents": book.price_cents,
        "stock": book.stock,
        "status": book.status,
        "reason": book.reason,
        "matched_csv_line": book.matched_csv_line or "",
        "match_detail": book.match_detail,
    }


DELETION_FIELDS = [
    "book_id", "slug", "title", "author", "isbn", "isbn13",
    "price_cents", "stock", "cover_image_url", "category_id",
    "status", "reason", "matched_csv_line", "match_detail",
]


def write_outputs(comp: Comparison, out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}

    # 1) The backup / proposed-deletion list (every missing book, full detail).
    p = out_dir / "website-books-missing-from-stock-report.csv"
    with p.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=DELETION_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for book in comp.missing:
            writer.writerow(_book_row_to_csv(book))
    paths["deletion_list"] = p

    # 2) Ambiguous + protected records, kept separate and never deleted.
    p = out_dir / "website-books-excluded-from-deletion.csv"
    with p.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=DELETION_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for book in comp.ambiguous + comp.protected + comp.no_key:
            writer.writerow(_book_row_to_csv(book))
    paths["excluded"] = p

    # 3) CSV rows with no website match.
    p = out_dir / "stock-rows-missing-from-website.csv"
    with p.open("w", encoding="utf-8", newline="") as handle:
        fields = ["line", "code", "isbn_raw", "isbn", "isbn_status", "title",
                  "author", "category", "subject", "publisher", "year", "binding"]
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in comp.csv_only:
            writer.writerow(row.__dict__)
    paths["csv_only"] = p

    # 4) Machine-readable summary for the report step.
    summary = {
        "total_books_before": comp.total_books,
        "total_csv_rows": comp.total_csv_rows,
        "csv_meta_rows_ignored": comp.csv_meta_rows,
        "csv_real_rows": comp.csv_real_rows,
        "matched_total": len(comp.matched),
        "matched_isbn": sum(1 for b in comp.matched if b.status == MATCHED_ISBN),
        "matched_title_author": sum(
            1 for b in comp.matched if b.status == MATCHED_TITLE_AUTHOR
        ),
        "missing_from_csv": len(comp.missing),
        "ambiguous_excluded": len(comp.ambiguous),
        "protected_by_orders": len(comp.protected),
        "no_usable_key": len(comp.no_key),
        "csv_rows_not_on_website": len(comp.csv_only),
        "csv_duplicate_isbns": len(comp.csv_duplicate_isbns),
        "csv_duplicate_extra_rows": sum(
            v - 1 for v in comp.csv_duplicate_isbns.values()
        ),
        "db_duplicate_isbns": len(comp.db_duplicate_isbns),
        "csv_invalid_isbns": len(comp.csv_invalid_isbns),
        "csv_blank_isbns": len(comp.csv_blank_isbns),
    }
    p = out_dir / ".stock-comparison-summary.json"
    p.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    paths["summary"] = p
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", required=True, help="path to the stock CSV")
    parser.add_argument(
        "--out",
        default=".",
        help="directory for the comparison artefacts (no DB writes)",
    )
    args = parser.parse_args()

    csv_path = Path(args.csv)
    if not csv_path.exists():
        raise SystemExit(f"CSV not found: {csv_path}")

    print(f"Supabase: {bool(settings.supabase_url)}")
    csv_rows, comp = load_csv(csv_path)
    print(f"CSV rows read:        {comp.total_csv_rows}")
    print(f"  meta/header rows:   {comp.csv_meta_rows}")
    print(f"  real book rows:     {comp.csv_real_rows}")
    print(f"  invalid ISBNs:      {len(comp.csv_invalid_isbns)}")
    print(f"  blank ISBNs:        {len(comp.csv_blank_isbns)}")

    books = fetch_books()
    print(f"website books:        {len(books)}")

    ordered = fetch_ordered_book_ids()
    print(f"books referenced by order_items: {len(ordered)}")

    compare(books, csv_rows, ordered, comp)
    paths = write_outputs(comp, Path(args.out))

    print("\n--- result ---")
    print(f"matched (in CSV):      {len(comp.matched)}")
    print(f"missing from CSV:      {len(comp.missing)}")
    print(f"ambiguous (excluded):  {len(comp.ambiguous)}")
    print(f"protected by orders:   {len(comp.protected)}")
    print(f"no usable key:         {len(comp.no_key)}")
    print(f"CSV-only rows:         {len(comp.csv_only)}")
    for name, path in paths.items():
        print(f"written [{name}]: {path}")


if __name__ == "__main__":
    main()




