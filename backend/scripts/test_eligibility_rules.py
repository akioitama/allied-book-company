"""Offline tests for the record-level eligibility rules (option C).

Read-only: no network, no database. Run:

    python -m scripts.test_eligibility_rules

Covers:
  * duplicate stock rows for one successful book are excluded (requirement 3),
  * rows with no live book become `unresolved`, not eligible (requirements 4-6),
  * successful Amazon book records are excluded by book id, not row status (6),
  * a row is NOT excluded merely because its cover came from Amazon,
  * previously approved inclusion rules still hold.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.analyse_fallback_eligibility import (  # noqa: E402
    AUTO_IMPORT,
    DEDUPLICATED,
    PENDING_APPROVAL,
    UNRESOLVED,
    UPDATED,
    apply_record_level_rules,
    dedupe_by_book,
    resolve_book_id,
    successful_book_ids,
)

results: list[tuple[str, bool, str]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    results.append((label, bool(ok), detail))
    print(("  ok   " if ok else "  FAIL ") + label + (f"   [{detail}]" if detail and not ok else ""))


def item(line: int, status: str, book_id, code: str = "C1", isbn: str = "9780306406157") -> dict:
    return {"line_number": line, "status": status, "book_id": book_id, "code": code, "isbn": isbn}


def row(line: int, decision: str, book_id: str, status: str = "Skipped") -> dict:
    return {
        "line": line,
        "code": "C1",
        "isbn": "9780306406157",
        "book_id": book_id,
        "status": status,
        "decision": decision,
        "why": "",
    }


def test_exclusion_set() -> None:
    print("\nexclusion set (book ids)")
    items = [
        item(1, UPDATED, "book-A"),
        item(2, UPDATED, "book-A"),        # duplicate row, same book
        item(3, UPDATED, "book-B"),
        item(4, "Skipped", "book-C"),      # not successful
        item(5, UPDATED, None),            # successful but no book id (guarded)
        item(6, "Failed", None),
    ]
    books = successful_book_ids(items)
    check("distinct ids only", books == {"book-A", "book-B"}, str(books))
    check("duplicate rows collapse to book ids", len(books) == 2)
    check("row without a book_id adds nothing", None not in books)


def test_resolution() -> None:
    print("\nbook resolution")
    check("item book_id wins", resolve_book_id({"book_id": "from-item"}, {"id": "from-sku"}) == "from-item")
    check("falls back to live SKU row", resolve_book_id({}, {"id": "from-sku"}) == "from-sku")
    check("no live row -> empty", resolve_book_id({}, None) == "")
    check("null book_id falls through", resolve_book_id({"book_id": None}, {"id": "x"}) == "x")


def test_duplicate_book_exclusion() -> None:
    print("\nduplicate rows of a successful book")
    rows = [
        row(1, PENDING_APPROVAL, "book-A", UPDATED),   # the row Job 1 updated
        row(2, PENDING_APPROVAL, "book-A"),            # duplicate stock row
        row(3, AUTO_IMPORT, "book-A"),                 # same book, placeholder row
        row(4, PENDING_APPROVAL, "book-Z"),            # unrelated book stays eligible
    ]
    stats = apply_record_level_rules(rows, {"book-A"})
    check("updated row excluded", rows[0]["decision"] == "exclude")
    check("duplicate row excluded by book", rows[1]["decision"] == "exclude", rows[1]["decision"])
    check("third row for the same book excluded", rows[2]["decision"] == "exclude", rows[2]["decision"])
    check("unrelated book untouched", rows[3]["decision"] == PENDING_APPROVAL)
    check("duplicate count reported = 2", stats["duplicate_rows"] == 2, str(stats))
    check("reason mentions record-level match", "record-level" in rows[1]["why"], rows[1]["why"])
    check("no unresolved when books resolve", stats["unresolved_rows"] == 0, str(stats))


def test_unresolved() -> None:
    print("\nunresolved rows")
    rows = [
        row(1, PENDING_APPROVAL, ""),      # no book at all
        row(2, AUTO_IMPORT, ""),           # no book, placeholder cover
        row(3, PENDING_APPROVAL, "book-Y"),
    ]
    stats = apply_record_level_rules(rows, set())
    check("empty book -> unresolved", rows[0]["decision"] == UNRESOLVED, rows[0]["decision"])
    check("placeholder + no book -> unresolved", rows[1]["decision"] == UNRESOLVED)
    check("resolved book stays eligible", rows[2]["decision"] == PENDING_APPROVAL)
    check("unresolved count reported = 2", stats["unresolved_rows"] == 2, str(stats))
    check("reason explains why", "no live book record" in rows[0]["why"], rows[0]["why"])
    check("isbn preserved for investigation", rows[0]["isbn"] == "9780306406157")
    check("code preserved", rows[0]["code"] == "C1")
    check("line preserved", rows[0]["line"] == 1)
    check(
        "unresolved is not an eligible decision",
        rows[0]["decision"] not in (AUTO_IMPORT, PENDING_APPROVAL),
    )


def test_rule_ordering() -> None:
    print("\nrule ordering")
    rows = [row(1, PENDING_APPROVAL, "book-A")]
    apply_record_level_rules(rows, {"book-OTHER"})
    check("resolved but unrelated book stays pending", rows[0]["decision"] == PENDING_APPROVAL)

    rows2 = [row(1, UNRESOLVED, "book-A")]
    apply_record_level_rules(rows2, {"book-A"})
    check(
        "a row whose book was imported becomes excluded",
        rows2[0]["decision"] == "exclude",
        rows2[0]["decision"],
    )


def test_amazon_cover_not_grounds_for_exclusion() -> None:
    print("\nAmazon-sourced cover does not exclude")
    books = successful_book_ids([item(1, UPDATED, "book-A")])
    rows = [{**row(1, PENDING_APPROVAL, "book-B"), "cover_source": "amazon-isbn"}]
    stats = apply_record_level_rules(rows, books)
    check(
        "row with an Amazon cover but a different book stays eligible",
        rows[0]["decision"] == PENDING_APPROVAL,
        rows[0]["decision"],
    )
    check("nothing counted as duplicate", stats["duplicate_rows"] == 0)


def test_dedupe_by_book() -> None:
    print("\ndeduplication (option B)")
    rows = [
        row(1525, PENDING_APPROVAL, "book-A"),   # later line
        row(3, PENDING_APPROVAL, "book-A"),      # earlier line -> representative
        row(9, AUTO_IMPORT, "book-A"),           # earlier still -> representative
        row(4, PENDING_APPROVAL, "book-B"),      # single row, untouched
        {**row(7, PENDING_APPROVAL, "book-C"), "isbn": "9780000000002"},
    ]
    stats = dedupe_by_book(rows)
    check("one representative per book", stats["duplicate_groups"] == 1, str(stats))
    check("two rows merged", stats["rows_merged"] == 2, str(stats))
    rep = next(r for r in rows if r["line"] == 3)
    check(
        "representative is the lowest line and keeps its own decision",
        rep["decision"] == PENDING_APPROVAL,
        rep["decision"],
    )
    check("duplicate lines recorded", rep["duplicate_lines"] == [9, 1525], str(rep["duplicate_lines"]))
    check("row_count recorded", rep["row_count"] == 3, str(rep["row_count"]))
    check("codes recorded", rep["duplicate_codes"] == ["C1"], str(rep["duplicate_codes"]))

    dup = next(r for r in rows if r["line"] == 1525)
    check("duplicate row marked deduplicated", dup["decision"] == "deduplicated")
    check("duplicate points at its representative", dup["represents_line"] == 3, str(dup["represents_line"]))
    check("duplicate keeps its ISBN", dup["isbn"] == "9780306406157")
    check("duplicate keeps its CODE", dup["code"] == "C1")
    check("duplicate keeps its line", dup["line"] == 1525)
    check("reason explains the mapping", "represented by CSV line 3" in dup["why"], dup["why"])

    check("single-row book untouched", next(r for r in rows if r["line"] == 4)["decision"] == PENDING_APPROVAL)
    check("other book untouched", next(r for r in rows if r["line"] == 7)["decision"] == PENDING_APPROVAL)
    check("no duplicate_lines on a single-row book", not next(r for r in rows if r["line"] == 4).get("duplicate_lines"))


def test_dedupe_scope_and_safety() -> None:
    print("\ndedupe scope and safety")
    # Excluded / unresolved / already-deduplicated rows are never grouped.
    rows = [
        {**row(1, "exclude", "book-X")},
        {**row(2, "exclude", "book-X")},
        {**row(3, UNRESOLVED, "")},
        {**row(4, UNRESOLVED, "")},
    ]
    stats = dedupe_by_book(rows)
    check("excluded rows are not deduplicated", stats["rows_merged"] == 0, str(stats))
    check("excluded rows keep their decision", rows[0]["decision"] == "exclude")

    # Dedup must not drop the unique-ISBN scope: duplicates share the ISBN.
    rows2 = [
        row(10, PENDING_APPROVAL, "book-D"),
        row(20, PENDING_APPROVAL, "book-D"),
    ]
    before = len({r["isbn"] for r in rows2})
    stats2 = dedupe_by_book(rows2)
    after = len({r["isbn"] for r in rows2 if r["decision"] in (AUTO_IMPORT, PENDING_APPROVAL)})
    check("unique ISBN count unchanged by dedup", before == after == 1, f"{before}->{after}")
    check("one row merged", stats2["rows_merged"] == 1)

    # Three rows, mixed decisions: representative is the lowest line regardless.
    rows3 = [
        row(30, AUTO_IMPORT, "book-E"),
        row(11, PENDING_APPROVAL, "book-E"),
        row(25, AUTO_IMPORT, "book-E"),
    ]
    dedupe_by_book(rows3)
    check("representative is the lowest line even with mixed decisions",
          next(r for r in rows3 if r["line"] == 11)["decision"] == PENDING_APPROVAL)
    check("both others deduplicated",
          sorted(r["line"] for r in rows3 if r["decision"] == "deduplicated") == [25, 30])

    # A book with no book_id is never grouped (it is unresolved, not queueable).
    rows4 = [row(1, PENDING_APPROVAL, ""), row(2, PENDING_APPROVAL, "")]
    stats4 = dedupe_by_book(rows4)
    check("blank book ids are not grouped", stats4["rows_merged"] == 0, str(stats4))


def main() -> int:
    test_exclusion_set()
    test_resolution()
    test_duplicate_book_exclusion()
    test_unresolved()
    test_rule_ordering()
    test_amazon_cover_not_grounds_for_exclusion()
    test_dedupe_by_book()
    test_dedupe_scope_and_safety()

    failed = [(l, d) for l, ok, d in results if not ok]
    print("\n" + "=" * 70)
    print(f"{len(results) - len(failed)} passed · {len(failed)} failed · {len(results)} checks")
    for label, detail in failed:
        print(f"  FAIL  {label}   [{detail}]")
    print("=" * 70)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
