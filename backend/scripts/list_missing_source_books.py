"""Identify catalogue books whose stock-CSV row has no WEB LINK (READ-ONLY).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.list_missing_source_books --csv "<path>"

Writes docs/missing-source-books-targets.csv and prints counts. Reads the CSV and
`books`; writes nothing to Supabase.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.compare_stock_csv import (  # noqa: E402
    book_isbn_variants,
    fetch_books,
    load_csv,
    norm_author,
    norm_text,
    title_author_key,
)

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", required=True)
    parser.add_argument("--out", default=str(ROOT / "docs"))
    args = parser.parse_args()

    csv_path = Path(args.csv)
    # Re-read with WEB LINK included; load_csv ignores unknown columns.
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        raw_rows = list(csv.DictReader(handle))

    no_link: list[dict[str, str]] = []
    with_link = 0
    for raw in raw_rows:
        title = (raw.get("TITLE") or "").strip()
        isbn = (raw.get("ISBN") or "").strip()
        if not title and not isbn:
            continue
        link = (raw.get("WEB LINK") or "").strip()
        if link:
            with_link += 1
        else:
            no_link.append(raw)

    print(f"CSV rows with a web link:    {with_link}")
    print(f"CSV rows WITHOUT a web link: {len(no_link)}")

    # Which of those no-link rows correspond to a book we actually sell?
    books = fetch_books()
    by_isbn: dict[str, list[str]] = defaultdict(list)
    by_title: dict[str, list[str]] = defaultdict(list)
    for book in books:
        for norm, _ in book_isbn_variants(book):
            by_isbn[norm].append(book.id)
        by_title[title_author_key(book.title, book.author)].append(book.id)

    matched = 0
    unmatched = 0
    publishers = Counter()
    for raw in no_link:
        isbn = (raw.get("ISBN") or "").strip()
        from scripts.compare_stock_csv import normalise_isbn  # noqa: E402

        norm, status = normalise_isbn(isbn)
        hit = by_isbn.get(norm) if status in ("isbn13", "isbn10") else None
        if not hit:
            key = title_author_key(raw.get("TITLE"), raw.get("AUTHOR"))
            hit = by_title.get(key) or None
        if hit:
            matched += 1
            publishers[(raw.get("PUBLISHERS") or "").strip().upper()] += 1
        else:
            unmatched += 1

    print(f"  … of which ARE on the website:   {matched}")
    print(f"  … of which are NOT on the website: {unmatched}")
    print("\ntop publishers among the no-link set:")
    for name, count in publishers.most_common(15):
        print(f"  {name[:42]:42s} {count}")

    out = Path(args.out) / "missing-source-books-targets.csv"
    with out.open("w", encoding="utf-8", newline="") as handle:
        fields = ["CATEGORY", "SUBJECT", "CODE", "ISBN", "AUTHOR", "TITLE",
                  "BINDING", "YEAR", "PUBLISHERS", "CUR", "LIST PRICE"]
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for raw in no_link:
            writer.writerow(raw)
    print(f"\nwritten: {out}")


if __name__ == "__main__":
    main()
