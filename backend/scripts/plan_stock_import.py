"""Analyse the missing-stock set: School exclusion, groups A/B/C, category map.

READ-ONLY. Prints a breakdown and writes nothing to Supabase.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.plan_stock_import --csv "<path>"
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from scripts.compare_stock_csv import (  # noqa: E402
    book_isbn_variants,
    fetch_books,
    normalise_isbn,
    norm_text,
    title_author_key,
)

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
SCHOOL_CATEGORY = "BOOKS FOR SCHOOL"


def load_categories(client) -> dict[str, dict]:
    rows = client.table("categories").select("id,slug,name").limit(1000).execute().data
    return {r["slug"]: r for r in rows}


def slugify(value: str) -> str:
    """CSV text -> shelf slug, following the existing catalogue convention.

    The live shelves spell ampersands out (`SCIENCE & TECHNOLOGY` ->
    `science-and-technology`), so `&` must become `and` before slugifying or
    every parent lookup fails.
    """
    text = (value or "").strip().lower().replace("&", " and ")
    out: list[str] = []
    for ch in text:
        if ch.isalnum():
            out.append(ch)
        elif out and out[-1] != "-":
            out.append("-")
    return "".join(out).strip("-")


def analyse(raw: list[dict], books: list, cats: dict[str, dict],
            resolved: dict[str, str]) -> dict:
    """Plan the import.

    `resolved` maps CSV CODE -> authoritative shelf slug, produced by the
    project's own `scripts/build_subject_catalog.js`. Using it means this import
    assigns exactly the shelves the existing catalogue would, with no invented
    mappings.
    """
    db_isbns: set[str] = set()
    db_titles: set[str] = set()
    for b in books:
        for norm, _ in book_isbn_variants(b):
            db_isbns.add(norm)
        db_titles.add(title_author_key(b.title, b.author))

    school_slugs = {"books-for-school"}
    school_slugs |= {s for s in cats if s.startswith("books-for-school--")}

    by_key: dict[str, dict] = {}
    row_count = 0

    for line_no, r in enumerate(raw, start=2):
        title = (r.get("TITLE") or "").strip()
        isbn_raw = (r.get("ISBN") or "").strip()
        if not title and not isbn_raw:
            continue
        row_count += 1

        cat = (r.get("CATEGORY") or "").strip()
        subject = (r.get("SUBJECT") or "").strip()
        code = (r.get("CODE") or "").strip()
        slug = resolved.get(code, "")
        # A book is School if EITHER the stock sheet files it under the School
        # category OR the resolver assigns a School shelf. The brief is explicit:
        # if a book belongs to School and another section, exclude the whole book.
        is_school_row = (
            cat.upper() == SCHOOL_CATEGORY.upper()
            or slug in school_slugs
        )

        norm, status = normalise_isbn(isbn_raw)
        valid_isbn = status in ("isbn13", "isbn10")
        key = norm if valid_isbn else f"T:{title_author_key(title, r.get('AUTHOR'))}"

        entry = by_key.setdefault(key, {
            "key": key,
            "isbn": norm if valid_isbn else "",
            "isbn_raw": isbn_raw,
            "isbn_status": status,
            "title": title,
            "author": (r.get("AUTHOR") or "").strip(),
            "publisher": (r.get("PUBLISHERS") or "").strip(),
            "year": (r.get("YEAR") or "").strip(),
            "binding": (r.get("BINDING") or "").strip(),
            "qty": (r.get("QTY") or "").strip(),
            "code": code,
            "csv_lines": [],
            "slugs": set(),
            "subjects": set(),
            "school": False,
        })
        entry["csv_lines"].append(line_no)
        if is_school_row:
            entry["school"] = True          # whole book excluded
        elif slug:
            entry["slugs"].add(slug)
            if subject:
                entry["subjects"].add(subject)

    # Books already on the website are not candidates.
    missing: list[dict] = []
    already = 0
    for entry in by_key.values():
        if entry["isbn"]:
            on_site = entry["isbn"] in db_isbns
        else:
            on_site = title_author_key(entry["title"], entry["author"]) in db_titles
        if on_site:
            already += 1
            continue
        missing.append(entry)

    group_a, group_b, unmapped = [], [], []
    for e in missing:
        if e["school"]:
            continue
        if e["isbn_status"] not in ("isbn13", "isbn10"):
            group_b.append(e)          # invalid/missing ISBN -> manual review
            continue
        slugs = sorted(s for s in e["slugs"] if s in cats and s not in school_slugs)
        if not slugs:
            unmapped.append(e)         # never force a mapping
            continue
        e["target_slugs"] = slugs
        group_a.append(e)

    schools = [e for e in missing if e["school"]]

    return {
        "row_count": row_count,
        "distinct_books": len(by_key),
        "already_on_site": already,
        "missing_books": len(missing),
        "school_books": len(schools),
        "school_rows": sum(len(e["csv_lines"]) for e in schools),
        "group_a": group_a,
        "group_b": group_b,
        "unmapped": unmapped,
        "all_missing": missing,
    }



def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", required=True)
    parser.add_argument(
        "--resolved",
        default=str(ROOT / ".tmp-subject-resolve" / "subjects_staging.csv"),
        help="subjects_staging.csv from scripts/build_subject_catalog.js",
    )
    args = parser.parse_args()

    with Path(args.csv).open(encoding="utf-8-sig", newline="") as handle:
        raw = list(csv.DictReader(handle))

    staging = Path(args.resolved)
    if not staging.exists():
        raise SystemExit(f"resolved shelf file not found: {staging}")
    with staging.open(encoding="utf-8-sig", newline="") as handle:
        resolved = {
            (r.get("code") or "").strip(): (r.get("slug") or "").strip()
            for r in csv.DictReader(handle)
        }

    from supabase import create_client

    client = create_client(settings.supabase_url, settings.supabase_service_role_key)
    cats = load_categories(client)
    books = fetch_books()

    result = analyse(raw, books, cats, resolved)

    print(f"CSV rows (non-blank):        {result['row_count']}")
    print(f"Distinct books in CSV:       {result['distinct_books']}")
    print(f"Already on website:          {result['already_on_site']}")
    print(f"Missing from website:        {result['missing_books']}")
    print(f"  School (excluded):         {result['school_books']} books / "
          f"{result['school_rows']} rows")
    print(f"  Group A (eligible):        {len(result['group_a'])}")
    print(f"  Group B (low confidence):  {len(result['group_b'])}")
    print(f"  Category unmapped:         {len(result['unmapped'])}")

    print("\nGroup A shelf distribution:")
    dist = Counter()
    for e in result["group_a"]:
        for slug in e["target_slugs"]:
            dist[slug] += 1
    for slug, count in dist.most_common(20):
        print(f"  {slug:50s} {count}")

    print("\nGroup A sample:")
    for e in result["group_a"][:5]:
        print(f"  {e['isbn']} | {e['title'][:44]:44s} | {','.join(e['target_slugs'])[:40]}")

    print("\nUnmapped sample:")
    for e in result["unmapped"][:10]:
        print(f"  {e['isbn']} | {e['title'][:40]:40s} | "
              f"{sorted(e['slugs'])[:2]} | subjects={sorted(e['subjects'])[:2]}")

    print("\nSchool books sample:")
    for e in result["all_missing"]:
        if e["school"]:
            print(f"  {e['isbn_raw']} | {e['title'][:50]}")
            break


if __name__ == "__main__":
    main()

