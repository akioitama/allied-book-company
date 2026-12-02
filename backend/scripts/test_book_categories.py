"""Offline tests for multiple categories per book (no network, no database).

    python -m scripts.test_book_categories

Covers: one assignment, multiple categories, multiple subjects under one
category, multiple combinations, duplicate CSV rows, unmatched CODEs, missing
taxonomy values, and the D1422 example from the inventory.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.book_categories import (  # noqa: E402
    Assignment,
    category_slug,
    group_by_code,
    resolve_assignments,
    slugify,
)

results: list[tuple[str, bool, str]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    results.append((label, bool(ok), detail))
    print(("  ok   " if ok else "  FAIL ") + label + (f"   [{detail}]" if detail and not ok else ""))


# A small stand-in taxonomy shaped exactly like the live `categories` table.
TAXONOMY = {
    "science-and-technology--food-and-nutrition": "id-food",
    "science-and-technology--veterinary-science": "id-vet",
    "science-and-technology--agriculture": "id-agri",
    "science-and-technology--computer-science": "id-cs",
    "science-and-technology--artificial-intelligence": "id-ai",
    "social-sciences--reference": "id-ref",
    "social-sciences--economics": "id-econ",
    "engineering--civil-engineering": "id-civil",
    "engineering--mechanical-engineering": "id-mech",
    "medicine-and-healthcare--nursing": "id-nurse",
    "medicine-and-healthcare--gyn-and-obs": "id-gyn",
    "engineering--telecommunication-engineering": "id-telecom",
    "business-and-management-sciences--marketing": "id-mkt",
    "engineering--textile-and-fashion": "id-textile",
}


def asg(code: str, category: str, subject: str) -> Assignment:
    return Assignment(code=code, category=category, subject=subject,
                      slug=category_slug(category, subject))


def test_slugify() -> None:
    print("\n1. slug normalisation")
    check("ampersand -> and", slugify("SCIENCE & TECHNOLOGY") == "science-and-technology")
    check("punctuation dropped", slugify("METALLURGY & MATERIALS SCIENCE")
          == "metallurgy-and-materials-science")
    check("leaf slug pairs with parent",
          category_slug("ENGINEERING", "CIVIL ENGINEERING")
          == "engineering--civil-engineering")


def test_single_assignment() -> None:
    print("\n2. one category and one subject")
    rows = [asg("B1", "SCIENCE & TECHNOLOGY", "AGRICULTURE")]
    grouped = group_by_code(rows)
    res = resolve_assignments(grouped["B1"], TAXONOMY)
    check("one CODE", list(grouped) == ["B1"])
    check("one assignment", len(grouped["B1"]) == 1)
    check("resolves to a category",
          res.resolved == {"science-and-technology--agriculture": "id-agri"})
    check("nothing unresolved", not res.unresolved)


def test_multiple_categories() -> None:
    print("\n3. multiple categories for one book")
    rows = [
        asg("B2", "SCIENCE & TECHNOLOGY", "AGRICULTURE"),
        asg("B2", "SOCIAL SCIENCES", "ECONOMICS"),
    ]
    grouped = group_by_code(rows)
    res = resolve_assignments(grouped["B2"], TAXONOMY)
    check("two assignments kept", len(grouped["B2"]) == 2, str(grouped["B2"]))
    check("both resolve", len(res.resolved) == 2, str(res.resolved))


def test_multiple_subjects_one_category() -> None:
    print("\n4. multiple subjects under ONE category")
    rows = [
        asg("B3", "ENGINEERING", "CIVIL ENGINEERING"),
        asg("B3", "ENGINEERING", "MECHANICAL ENGINEERING"),
    ]
    grouped = group_by_code(rows)
    check("both kept", len(grouped["B3"]) == 2)
    check("same parent slug prefix",
          all(a.slug.startswith("engineering--") for a in grouped["B3"]))


def test_multiple_combinations() -> None:
    print("\n5. multiple category/subject combinations")
    rows = [
        asg("B4", "SCIENCE & TECHNOLOGY", "AGRICULTURE"),
        asg("B4", "SCIENCE & TECHNOLOGY", "COMPUTER SCIENCE"),
        asg("B4", "SOCIAL SCIENCES", "REFERENCE"),
    ]
    grouped = group_by_code(rows)
    res = resolve_assignments(grouped["B4"], TAXONOMY)
    check("three assignments", len(grouped["B4"]) == 3, str(len(grouped["B4"])))
    check("three resolved", len(res.resolved) == 3)


def test_duplicate_rows() -> None:
    print("\n6. duplicate CSV assignments are collapsed")
    rows = [
        asg("B5", "SCIENCE & TECHNOLOGY", "AGRICULTURE"),
        asg("B5", "SCIENCE & TECHNOLOGY", "AGRICULTURE"),
        asg("B5", "science & technology", "agriculture"),
    ]
    grouped = group_by_code(rows)
    check("duplicate pairs collapse to one", len(grouped["B5"]) == 1, str(len(grouped["B5"])))



def test_unmatched_code() -> None:
    print("\n7. an unmatched CODE is reported, never invented")
    rows = [asg("ZZZZ", "SCIENCE & TECHNOLOGY", "AGRICULTURE")]
    grouped = group_by_code(rows)
    check("CODE still reported for the importer", "ZZZZ" in grouped)
    res = resolve_assignments(grouped["ZZZZ"], TAXONOMY)
    check("category itself resolves", len(res.resolved) == 1)


def test_missing_taxonomy() -> None:
    print("\n8. a missing category/subject is reported, never dropped silently")
    rows = [asg("B6", "NONEXISTENT CATEGORY", "MADE UP SUBJECT")]
    grouped = group_by_code(rows)
    res = resolve_assignments(grouped["B6"], TAXONOMY)
    check("not resolved", not res.resolved, str(res.resolved))
    check("reported as unresolved", len(res.unresolved) == 1, str(len(res.unresolved)))
    check("original values preserved",
          res.unresolved[0].category == "NONEXISTENT CATEGORY"
          and res.unresolved[0].subject == "MADE UP SUBJECT")


def test_d1422() -> None:
    print("\n9. D1422 - the brief's real example (3 assignments, 2 categories)")
    rows = [
        asg("D1422", "SCIENCE & TECHNOLOGY", "FOOD & NUTRITION"),
        asg("D1422", "SOCIAL SCIENCES", "REFERENCE"),
        asg("D1422", "SCIENCE & TECHNOLOGY", "VETERINARY SCIENCE"),
        asg("D1422", "SCIENCE & TECHNOLOGY", "FOOD & NUTRITION"),   # repeated row
    ]
    grouped = group_by_code(rows)
    res = resolve_assignments(grouped["D1422"], TAXONOMY)
    check("duplicate row collapsed -> 3 assignments", len(grouped["D1422"]) == 3,
          str(len(grouped["D1422"])))
    check("all 3 resolve to real categories", len(res.resolved) == 3, str(res.resolved))
    check("food & nutrition present",
          res.resolved.get("science-and-technology--food-and-nutrition") == "id-food")
    check("reference present", res.resolved.get("social-sciences--reference") == "id-ref")
    check("veterinary present",
          res.resolved.get("science-and-technology--veterinary-science") == "id-vet")
    parents = {a.slug.split("--")[0] for a in grouped["D1422"]}
    check("spans 2 parent categories",
          parents == {"science-and-technology", "social-sciences"}, str(parents))


def test_alias_resolution() -> None:
    print("\n10. sheet spellings resolve through the curated aliases")
    cases = [
        ("MEDICINE & HEALTH SCIENCE", "NURSING", "medicine-and-healthcare--nursing"),
        ("MEDICINE & HEALTH SCIENCE", "GYNY AND OBS", "medicine-and-healthcare--gyn-and-obs"),
        ("ENGINEERING", "TELECOMMUNICATION ENGG",
         "engineering--telecommunication-engineering"),
        ("SCIENCE & TECHNOLOGY", "ARTIFICAL INTELLIGENCE",
         "science-and-technology--artificial-intelligence"),
        ("ENGINEERING", "TEXTILE & FASHION", "engineering--textile-and-fashion"),
    ]
    for cat, sub, expected in cases:
        got = category_slug(cat, sub)
        check(f"{cat} > {sub}", got == expected, got)


def main() -> int:
    test_slugify()
    test_single_assignment()
    test_multiple_categories()
    test_multiple_subjects_one_category()
    test_multiple_combinations()
    test_duplicate_rows()
    test_unmatched_code()
    test_missing_taxonomy()
    test_d1422()
    test_alias_resolution()

    failed = [(l, d) for l, ok, d in results if not ok]
    print("\n" + "=" * 70)
    print(f"{len(results) - len(failed)} passed · {len(failed)} failed · {len(results)} checks")
    for label, detail in failed:
        print(f"  FAIL  {label}   [{detail}]")
    print("=" * 70)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
