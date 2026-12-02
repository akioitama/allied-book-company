"""Offline tests for the category importer (no network, no database writes).

    python -m scripts.test_import_book_categories

Covers: CODE matching, unmatched/ambiguous CODEs, multiple categories and
subjects, duplicate assignments, unresolved taxonomy pairs, pre-existing
assignments, D1422, idempotency, dry-run purity and book-field immutability.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.book_categories import Assignment, category_slug  # noqa: E402
from scripts.import_book_categories import build_plan, sku_index  # noqa: E402

results: list[tuple[str, bool, str]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    results.append((label, bool(ok), detail))
    print(("  ok   " if ok else "  FAIL ") + label + (f"   [{detail}]" if detail and not ok else ""))


SLUGS = {
    "science-and-technology--food-and-nutrition": "c-food",
    "science-and-technology--veterinary-science": "c-vet",
    "science-and-technology--agriculture": "c-agri",
    "science-and-technology--computer-science": "c-cs",
    "social-sciences--reference": "c-ref",
    "social-sciences--economics": "c-econ",
    "engineering--civil-engineering": "c-civil",
    "engineering--mechanical-engineering": "c-mech",
    "engineering--fine-art": "c-fineart",
}


def book(bid: str, sku: str, title: str = "T", **extra) -> dict:
    return {"id": bid, "slug": bid, "title": title, "isbn": None, "isbn13": None,
            "category_id": None, "metadata": {"sku": sku}, **extra}


def a(code: str, cat: str, sub: str) -> Assignment:
    return Assignment(code=code, category=cat, subject=sub, slug=category_slug(cat, sub))


# ---------------------------------------------------------------------------
def test_sku_index_and_matching() -> None:
    print("\n1. CODE matching through metadata.sku")
    books = [book("b1", "C8206"), book("b2", "D5658"), book("b3", "")]
    idx = sku_index(books)
    check("sku index built", set(idx) == {"C8206", "D5658"}, str(set(idx)))
    check("blank sku ignored", "" not in idx)

    plan = build_plan([a("C8206", "SCIENCE & TECHNOLOGY", "AGRICULTURE")],
                      books, SLUGS, set())
    check("matched CODE produces an insert", len(plan["to_insert"]) == 1)
    check("no unmatched", not plan["unmatched_codes"])


def test_unmatched_code() -> None:
    print("\n2. unmatched CODE is reported, not guessed")
    plan = build_plan([a("NOPE1", "SCIENCE & TECHNOLOGY", "AGRICULTURE")],
                      [book("b1", "C8206")], SLUGS, set())
    check("reported as unmatched", plan["unmatched_codes"] == ["NOPE1"], str(plan["unmatched_codes"]))
    check("nothing proposed", not plan["proposed"], str(plan["proposed"]))


def test_ambiguous_code() -> None:
    print("\n3. ambiguous CODE (two books share one sku) is reported, not applied")
    books = [book("b1", "DUP"), book("b2", "DUP")]
    plan = build_plan([a("DUP", "SCIENCE & TECHNOLOGY", "AGRICULTURE")], books, SLUGS, set())
    check("reported as ambiguous", "DUP" in plan["ambiguous_codes"], str(plan["ambiguous_codes"]))
    check("both books listed", len(plan["ambiguous_codes"]["DUP"]) == 2)
    check("nothing proposed for it", not plan["proposed"])


def test_multiple_categories() -> None:
    print("\n4. a book with two different categories")
    rows = [a("B2", "SCIENCE & TECHNOLOGY", "AGRICULTURE"),
            a("B2", "SOCIAL SCIENCES", "ECONOMICS")]
    plan = build_plan(rows, [book("b2", "B2")], SLUGS, set())
    check("two assignments proposed", len(plan["proposed"]) == 2, str(plan["proposed"]))
    check("book counted as multi-category", len(plan["per_book"]["b2"]) == 2)


def test_multiple_subjects() -> None:
    print("\n5. two subjects under ONE category")
    rows = [a("B3", "ENGINEERING", "CIVIL ENGINEERING"),
            a("B3", "ENGINEERING", "MECHANICAL ENGINEERING")]
    plan = build_plan(rows, [book("b3", "B3")], SLUGS, set())
    check("both subjects proposed", len(plan["proposed"]) == 2, str(plan["proposed"]))


def test_duplicates_removed() -> None:
    print("\n6. duplicate CSV assignments collapse to one")
    rows = [a("B5", "SCIENCE & TECHNOLOGY", "AGRICULTURE"),
            a("B5", "SCIENCE & TECHNOLOGY", "AGRICULTURE"),
            a("B5", "science & technology", "agriculture")]
    plan = build_plan(rows, [book("b5", "B5")], SLUGS, set())
    check("one proposal only", len(plan["proposed"]) == 1, str(plan["proposed"]))


def test_unresolved_pair() -> None:
    print("\n7. unresolved taxonomy pair is reported")
    rows = [a("B6", "SCIENCE & TECHNOLOGY", "ELECTRONICS")]   # not in SLUGS
    plan = build_plan(rows, [book("b6", "B6")], SLUGS, set())
    check("pair reported", ("SCIENCE & TECHNOLOGY", "ELECTRONICS") in plan["unresolved"],
          str(plan["unresolved"]))
    check("code listed against it",
          plan["unresolved"][("SCIENCE & TECHNOLOGY", "ELECTRONICS")] == ["B6"])
    check("nothing proposed", not plan["proposed"])


def test_existing_assignments() -> None:
    print("\n8. an assignment that already exists is not re-inserted")
    rows = [a("B7", "SCIENCE & TECHNOLOGY", "AGRICULTURE")]
    existing = {("b7", "c-agri")}
    plan = build_plan(rows, [book("b7", "B7")], SLUGS, existing)
    check("counted as already present", len(plan["already_present"]) == 1)
    check("not in to_insert", not plan["to_insert"], str(plan["to_insert"]))



def test_d1422() -> None:
    print("\n9. D1422 - three assignments, two parents")
    rows = [
        a("D1422", "SCIENCE & TECHNOLOGY", "FOOD & NUTRITION"),
        a("D1422", "SOCIAL SCIENCES", "REFERENCE"),
        a("D1422", "SCIENCE & TECHNOLOGY", "VETERINARY SCIENCE"),
    ]
    books = [book("d1422", "D1422", "ENCYCLOPEDIA OF DAIRY SCIENCES 4 VOLS SET")]
    plan = build_plan(rows, books, SLUGS, set())
    check("three proposals", len(plan["proposed"]) == 3, str(plan["proposed"]))
    ids = {cid for (_b, cid) in plan["proposed"]}
    check("food + reference + vet", ids == {"c-food", "c-ref", "c-vet"}, str(ids))
    check("counted as multi-category", len(plan["per_book"]["d1422"]) == 3)


def test_idempotency() -> None:
    print("\n10. idempotency - a second run inserts nothing")
    rows = [a("B8", "SCIENCE & TECHNOLOGY", "AGRICULTURE"),
            a("B8", "SOCIAL SCIENCES", "ECONOMICS")]
    books = [book("b8", "B8")]
    first = build_plan(rows, books, SLUGS, set())
    check("first run proposes 2", len(first["to_insert"]) == 2)

    after = set(first["proposed"].keys())
    second = build_plan(rows, books, SLUGS, after)
    check("second run proposes 0", len(second["to_insert"]) == 0, str(second["to_insert"]))
    check("all counted as already present", len(second["already_present"]) == 2)


def test_dry_run_never_writes() -> None:
    print("\n11. plan building performs no I/O (dry run is pure)")
    import inspect
    from scripts import import_book_categories as mod

    src = inspect.getsource(mod.build_plan)
    for bad in ("httpx", ".post(", ".patch(", ".delete(", ".insert("):
        check(f"build_plan does not use {bad}", bad not in src)
    sig = inspect.signature(mod.main)
    check("main takes an argparse namespace", "args" in sig.parameters)


def test_books_unchanged() -> None:
    print("\n12. book fields are never modified by the plan")
    original = book("b9", "B9", "TITLE", isbn="9780470659434", isbn13="9780470659434",
                    category_id="c-old")
    snapshot = dict(original)
    plan = build_plan([a("B9", "SCIENCE & TECHNOLOGY", "AGRICULTURE")],
                      [original], SLUGS, set())
    check("plan produced an insert", len(plan["to_insert"]) == 1)
    check("book dict untouched", original == snapshot, str(original))
    check("category_id unchanged", original["category_id"] == "c-old")
    check("proposed entries are id pairs only",
          all(isinstance(b, str) and isinstance(c, str) for b, c in plan["proposed"]))


def test_cross_parent_not_forced() -> None:
    print("\n13. a subject is never moved to a different parent by name alone")
    got = category_slug("SOCIAL SCIENCES", "TEXTILE & FASHION")
    check("stays under social-sciences",
          got == "social-sciences--textile-and-fashion", got)
    plan = build_plan([a("B10", "SOCIAL SCIENCES", "TEXTILE & FASHION")],
                      [book("b10", "B10")], SLUGS, set())
    check("reported unresolved (not silently re-parented)",
          ("SOCIAL SCIENCES", "TEXTILE & FASHION") in plan["unresolved"])
    check("nothing proposed", not plan["proposed"])


def test_write_path_counts_real_inserts() -> None:
    print("\n14. the write path reports what the DATABASE accepted, not what we sent")
    import inspect
    from scripts import import_book_categories as mod

    src = inspect.getsource(mod.apply_inserts)
    check("asks for return=representation", "return=representation" in src)
    check("no longer counts sent rows blindly", "inserted += len(chunk)" not in src)
    check("uses on_conflict", "on_conflict" in src)
    check("has a canary before bulk", "canary" in src)
    check("returns skipped separately", '"skipped"' in src)


def main() -> int:
    test_sku_index_and_matching()
    test_unmatched_code()
    test_ambiguous_code()
    test_multiple_categories()
    test_multiple_subjects()
    test_duplicates_removed()
    test_unresolved_pair()
    test_existing_assignments()
    test_d1422()
    test_idempotency()
    test_dry_run_never_writes()
    test_books_unchanged()
    test_cross_parent_not_forced()
    test_write_path_counts_real_inserts()

    failed = [(l, d) for l, ok, d in results if not ok]
    print("\n" + "=" * 70)
    print(f"{len(results) - len(failed)} passed · {len(failed)} failed · {len(results)} checks")
    for label, detail in failed:
        print(f"  FAIL  {label}   [{detail}]")
    print("=" * 70)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
