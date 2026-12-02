"""Import multiple category assignments per book from the inventory CSV.

    python -m scripts.import_book_categories                 # dry run (default)
    python -m scripts.import_book_categories --write         # apply to Supabase

WHAT IT DOES
------------
Reads every `CATEGORY` + `SUBJECT` pair from the stock sheet, maps each pair onto
the existing 165-category taxonomy, matches the row's `CODE` to a book through
`books.metadata->>'sku'`, and (only with `--write`) inserts the distinct
`(book_id, category_id)` assignments into `book_categories`.

SAFETY
------
* **Dry run is the default.** Nothing is written without `--write`.
* It never creates, updates or deletes a book, a category, a cover, a price or a
  stock value. It only inserts rows into `book_categories`.
* It never touches `books.category_id` — that stays the book's primary shelf.
* Assignments that already exist are skipped, so re-running is idempotent.
* The database's `(book_id, category_id)` unique constraint is the final guard.
* Unmatched CODEs and unresolved taxonomy pairs are reported, never dropped.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.services.book_categories import (  # noqa: E402
    Assignment,
    category_slug,
    group_by_code,
    resolve_assignments,
)

# The stock sheet lives with the client's original downloads.
DEFAULT_CSV = Path(
    "c:/Users/LENOVO/Downloads/WEBSITE LIST 04-11-2026-Sheet1,"
    "WEBSITE LIST 04-11-2026-Sheet2/WEBSITE LIST 04-11-2026-Sheet1.csv"
)
REPORTS = Path(__file__).resolve().parents[2] / "docs"
PAGE = 1000


def _headers() -> dict[str, str]:
    key = settings.supabase_service_role_key
    return {"apikey": key, "Authorization": f"Bearer {key}"}


def _base() -> str:
    return settings.supabase_url.rstrip("/")


# ---------------------------------------------------------------------------
# 1. Read the sheet
# ---------------------------------------------------------------------------
def read_sheet(path: Path) -> tuple[list[Assignment], dict[str, list[dict]], int]:
    """(assignments, rows_by_code, total rows with a CODE)."""
    assignments: list[Assignment] = []
    rows_by_code: dict[str, list[dict]] = defaultdict(list)
    total = 0
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for raw in csv.DictReader(fh):
            code = (raw.get("CODE") or "").strip()
            if not code:
                continue
            total += 1
            rows_by_code[code].append(raw)
            category = (raw.get("CATEGORY") or "").strip()
            subject = (raw.get("SUBJECT") or "").strip()
            if not category:
                continue
            assignments.append(
                Assignment(code=code, category=category, subject=subject,
                           slug=category_slug(category, subject))
            )
    return assignments, dict(rows_by_code), total


# ---------------------------------------------------------------------------
# 2. Read the database (read-only)
# ---------------------------------------------------------------------------
async def fetch_categories(client: httpx.AsyncClient) -> dict[str, str]:
    """slug -> category id for the whole taxonomy (165 rows, one request)."""
    rows = (await client.get(f"{_base()}/rest/v1/categories",
                             params={"select": "id,slug", "limit": "1000"},
                             headers=_headers(), timeout=60)).json()
    return {(r.get("slug") or ""): r["id"] for r in rows if r.get("slug")}


async def fetch_books(client: httpx.AsyncClient) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    offset = 0
    while True:
        page = (await client.get(
            f"{_base()}/rest/v1/books",
            params={"select": "id,slug,title,isbn,isbn13,category_id,metadata",
                    "limit": str(PAGE), "offset": str(offset)},
            headers=_headers(), timeout=180)).json()
        if not isinstance(page, list):
            raise RuntimeError(f"books read failed: {str(page)[:200]}")
        out += page
        offset += len(page)
        if len(page) < PAGE:
            return out


async def fetch_existing(client: httpx.AsyncClient) -> set[tuple[str, str]]:
    """Every (book_id, category_id) already stored — the idempotency baseline."""
    out: set[tuple[str, str]] = set()
    offset = 0
    while True:
        page = (await client.get(
            f"{_base()}/rest/v1/book_categories",
            params={"select": "book_id,category_id", "limit": str(PAGE),
                    "offset": str(offset)},
            headers=_headers(), timeout=180)).json()
        if not isinstance(page, list):
            raise RuntimeError(f"book_categories read failed: {str(page)[:200]}")
        for r in page:
            out.add((r["book_id"], r["category_id"]))
        offset += len(page)
        if len(page) < PAGE:
            return out


# ---------------------------------------------------------------------------
# 3. Plan — pure logic, no I/O
# ---------------------------------------------------------------------------
def sku_index(books: list[dict]) -> dict[str, list[str]]:
    """`{sku: [book_id, ...]}` — a list so duplicates are detectable, not hidden."""
    out: dict[str, list[str]] = defaultdict(list)
    for b in books:
        meta = b.get("metadata") if isinstance(b.get("metadata"), dict) else {}
        sku = str((meta or {}).get("sku") or "").strip()
        if sku:
            out[sku].append(b["id"])
    return dict(out)


def build_plan(
    assignments: list[Assignment],
    books: list[dict],
    slug_to_id: dict[str, str],
    existing: set[tuple[str, str]],
) -> dict[str, Any]:
    """Work out exactly what would change. Pure: no I/O."""
    by_code = group_by_code(assignments)
    skus = sku_index(books)
    book_by_id = {b["id"]: b for b in books}

    unmatched_codes: list[str] = []
    ambiguous_codes: dict[str, list[str]] = {}
    unresolved: dict[tuple[str, str], list[str]] = {}
    proposed: dict[tuple[str, str], str] = {}
    per_book: dict[str, set[str]] = defaultdict(set)

    for code, code_assignments in by_code.items():
        ids = skus.get(code, [])
        if not ids:
            unmatched_codes.append(code)
            continue
        if len(ids) > 1:
            ambiguous_codes[code] = ids
            continue
        book_id = ids[0]
        res = resolve_assignments(code_assignments, slug_to_id)
        for a in res.unresolved:
            unresolved.setdefault((a.category, a.subject), []).append(code)
        for _slug, cid in res.resolved.items():
            per_book[book_id].add(cid)
            proposed[(book_id, cid)] = code

    already = {k for k in proposed if k in existing}
    to_insert = {k: v for k, v in proposed.items() if k not in existing}

    return {
        "by_code": by_code,
        "skus": skus,
        "book_by_id": book_by_id,
        "slug_to_id": slug_to_id,
        "unmatched_codes": sorted(unmatched_codes),
        "ambiguous_codes": ambiguous_codes,
        "unresolved": unresolved,
        "proposed": proposed,
        "already_present": already,
        "to_insert": to_insert,
        "per_book": per_book,
    }


# ---------------------------------------------------------------------------
# 4. Reports
# ---------------------------------------------------------------------------
def write_reports(plan: dict) -> dict[str, Path]:
    """Three CSVs: proposed assignments, unmatched CODEs, unresolved pairs."""
    REPORTS.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}

    p = REPORTS / "book-categories-proposed.csv"
    with p.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["code", "book_id", "book_title", "category_id", "status"])
        for (book_id, cid), code in sorted(plan["proposed"].items(), key=lambda kv: kv[1]):
            book = plan["book_by_id"].get(book_id, {})
            status = "already_present" if (book_id, cid) in plan["already_present"] else "new"
            w.writerow([code, book_id, book.get("title") or "", cid, status])
    written["proposed"] = p

    p = REPORTS / "book-categories-unmatched-codes.csv"
    with p.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["code", "reason", "csv_rows_for_code"])
        for code in plan["unmatched_codes"]:
            w.writerow([code, "no book carries this CODE in metadata.sku",
                        len(plan["by_code"].get(code, []))])
        for code, ids in plan["ambiguous_codes"].items():
            w.writerow([code, f"ambiguous: {len(ids)} books share this sku",
                        len(plan["by_code"].get(code, []))])
    written["unmatched"] = p

    p = REPORTS / "book-categories-unresolved-pairs.csv"
    with p.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["category", "subject", "mapped_slug", "codes_affected", "example_code"])
        for (category, subject), codes in sorted(plan["unresolved"].items()):
            w.writerow([category, subject, category_slug(category, subject),
                        len(codes), codes[0]])
    written["unresolved"] = p
    return written


def print_summary(plan: dict, total_rows: int, csv_codes: int, dry_run: bool) -> None:
    multi = {b: c for b, c in plan["per_book"].items() if len(c) > 1}
    dupes = sum(len(v) - len({a.slug for a in v}) for v in plan["by_code"].values())
    print("\n" + "=" * 74)
    print("DRY RUN - nothing was written" if dry_run else "WRITE RUN")
    print("=" * 74)
    matched = csv_codes - len(plan["unmatched_codes"]) - len(plan["ambiguous_codes"])
    print(f"  1. CSV rows with a CODE          : {total_rows}")
    print(f"  2. distinct CODEs                : {csv_codes}")
    print(f"  3. CODEs matched to a book       : {matched}")
    print(f"  4. unmatched CODEs               : {len(plan['unmatched_codes'])}")
    print(f"  5. ambiguous CODEs               : {len(plan['ambiguous_codes'])}")
    print(f"  6. unique resolved assignments   : {len(plan['proposed'])}")
    print(f"  7. duplicate assignments removed : {dupes}")
    print(f"  8. books with multiple categories: {len(multi)}")
    print(f"  9. unresolved category pairs     : {len(plan['unresolved'])}")
    print(f" 10. assignments already present   : {len(plan['already_present'])}")
    print(f" 11. NEW assignments to insert     : {len(plan['to_insert'])}")

    print("\n=== D1422 ===")
    ids = plan["skus"].get("D1422", [])
    if not ids:
        print("  D1422 has no matching book")
    else:
        book = plan["book_by_id"].get(ids[0], {})
        print(f"  book: {book.get('title')!r}")
        for a in plan["by_code"].get("D1422", []):
            cid = plan["slug_to_id"].get(a.slug)
            state = ("missing category" if cid is None
                     else "already present" if (ids[0], cid) in plan["already_present"]
                     else "NEW")
            print(f"    {a.category:<22} > {a.subject:<26} -> {a.slug:<52} {state}")


# ---------------------------------------------------------------------------
# 5. Write path (only with --write)
# ---------------------------------------------------------------------------
async def apply_inserts(
    client: httpx.AsyncClient,
    to_insert: dict,
    batch_size: int = 200,
) -> dict:
    """Insert new assignments and report what the DATABASE actually accepted.

    Counting rows we SENT would be a lie: PostgREST returns 201 with an empty
    body for rows skipped by `resolution=ignore-duplicates`. So we ask for
    `return=representation` and count those. A canary row goes first so a schema
    or permission problem surfaces before any bulk write.
    """
    pairs = sorted(to_insert)
    inserted_pairs: list[tuple[str, str]] = []
    skipped: list[tuple[str, str]] = []
    errors: list[str] = []

    def _post(chunk: list[tuple[str, str]]):
        body = [{"book_id": b, "category_id": c} for (b, c) in chunk]
        return client.post(
            f"{_base()}/rest/v1/book_categories",
            params={"on_conflict": "book_id,category_id"},
            headers={**_headers(), "Content-Type": "application/json",
                     "Prefer": "return=representation,resolution=ignore-duplicates"},
            json=body, timeout=120)

    # --- canary: one row, verified before we touch the rest ---
    res = await _post(pairs[:1])
    if res.status_code >= 400:
        return {"inserted": 0, "skipped": [], "errors": [
            f"canary rejected: {res.status_code} {res.text[:200]}"], "aborted": True}
    got = res.json()
    if len(got) == 1:
        inserted_pairs.append(pairs[0])
    else:
        skipped.append(pairs[0])
    print(f"  canary: HTTP {res.status_code}, returned {len(got)} row(s)")

    # --- the rest ---
    rest = pairs[1:]
    for i in range(0, len(rest), batch_size):
        chunk = rest[i:i + batch_size]
        try:
            res = await _post(chunk)
        except httpx.HTTPError as exc:
            errors.append(f"batch {i}: transport error {exc}")
            continue
        if res.status_code >= 400:
            errors.append(f"batch {i}: {res.status_code} {res.text[:200]}")
            continue
        returned = res.json()
        inserted_pairs.extend(chunk[:len(returned)])
        skipped.extend(chunk[len(returned):])
        print(f"  batch {i:>5}: sent {len(chunk):>3}, inserted {len(returned):>3}, "
              f"skipped {len(chunk) - len(returned):>3}")

    return {"inserted": len(inserted_pairs), "skipped": skipped,
            "errors": errors, "aborted": False}



# ---------------------------------------------------------------------------
# 6. CLI
# ---------------------------------------------------------------------------
async def main(args: argparse.Namespace) -> int:
    csv_path = Path(args.csv)
    if not csv_path.exists():
        print(f"CSV not found: {csv_path}")
        return 2

    assignments, rows_by_code, total_rows = read_sheet(csv_path)
    print(f"sheet: {csv_path.name}")
    print(f"  rows with a CODE : {total_rows}")
    print(f"  distinct CODEs   : {len(rows_by_code)}")
    print(f"  assignments      : {len(assignments)}")

    async with httpx.AsyncClient(timeout=180) as client:
        slug_to_id = await fetch_categories(client)
        books = await fetch_books(client)
        existing = await fetch_existing(client)
    print(f"  categories       : {len(slug_to_id)}")
    print(f"  books            : {len(books)}")
    print(f"  existing rows    : {len(existing)}")

    plan = build_plan(assignments, books, slug_to_id, existing)
    print_summary(plan, total_rows, len(rows_by_code), dry_run=not args.write)
    paths = write_reports(plan)
    print("\nreports:")
    for label, path in paths.items():
        print(f"  {label:<10} {path}")

    if not args.write:
        print("\nDry run only. Re-run with --write to apply.")
        return 0

    if not plan["to_insert"]:
        print("\nNothing to insert - the table is already up to date.")
        return 0

    async with httpx.AsyncClient(timeout=180) as client:
        result = await apply_inserts(client, plan["to_insert"])
        after = await fetch_existing(client)

    if result["aborted"]:
        print("\nABORTED - canary rejected, nothing written:")
        for e in result["errors"]:
            print(f"  {e}")
        return 1

    gained = len(after) - len(existing)
    print(f"\ninserted (per database response) : {result['inserted']}")
    print(f"skipped  (already existed)       : {len(result['skipped'])}")
    print(f"batch errors                     : {len(result['errors'])}")
    for e in result["errors"][:10]:
        print(f"  {e}")
    print(f"book_categories rows             : {len(existing)} -> {len(after)} "
          f"(+{gained})")

    # Cross-check: what we were told matches what the table now contains.
    ok = (gained == result["inserted"]
          and result["inserted"] + len(result["skipped"]) == len(plan["to_insert"]))
    print(f"reconciliation                   : {'OK' if ok else 'MISMATCH'}")
    if not ok:
        print(f"  expected rows to grow by {result['inserted']}, grew by {gained}; "
              f"inserted+skipped={result['inserted'] + len(result['skipped'])} "
              f"vs planned {len(plan['to_insert'])}")
    return 0 if ok and not result["errors"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv", default=str(DEFAULT_CSV))
    parser.add_argument("--write", action="store_true",
                        help="apply to Supabase (default is a dry run)")
    sys.exit(asyncio.run(main(parser.parse_args())))
