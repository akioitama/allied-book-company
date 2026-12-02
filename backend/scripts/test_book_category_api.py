"""Offline tests for the API's multi-category lookup (no network, no database).

    python -m scripts.test_book_category_api

Covers: API response shape, duplicate join rows, parent label correctness,
root shelves, the D1422 triple, and that the legacy `category_id` field is
still present for backward compatibility.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.schemas.models import BookCategoryOut, BookOut  # noqa: E402
from app.services.book_category_lookup import (  # noqa: E402
    _parent_slug,
    _split_label,
    build_category_entries,
    titlecase_slug,
)

results: list[tuple[str, bool, str]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    results.append((label, bool(ok), detail))
    print(("  ok   " if ok else "  FAIL ") + label + (f"   [{detail}]" if detail and not ok else ""))


# Real production taxonomy rows (names are the full labels in `categories`).
CATS = {
    "c-food": {"id": "c-food", "name": "Science & Technology · Food & Nutrition",
               "slug": "science-and-technology--food-and-nutrition"},
    "c-vet": {"id": "c-vet", "name": "Science & Technology · Veterinary Science",
              "slug": "science-and-technology--veterinary-science"},
    "c-ref": {"id": "c-ref", "name": "Social Sciences · Reference",
              "slug": "social-sciences--reference"},
    "c-eng": {"id": "c-eng", "name": "Engineering", "slug": "engineering"},
    "c-broad": {"id": "c-broad", "name": "Engineering · Broadcasting",
                "slug": "engineering--broadcasting"},
    "c-bus-studies": {"id": "c-bus-studies",
                      "name": "Business & Management Sciences · Business Studies",
                      "slug": "business-and-management-sciences--business-studies"},
}
BY_ID = {c["id"]: c for c in CATS.values()}
BY_SLUG = {c["slug"]: c for c in CATS.values()}


def rows(*ids: str) -> list[dict]:
    return [{"category_id": i} for i in ids]


def test_parent_helpers() -> None:
    print("\n1. slug/label helpers")
    check("parent slug extracted", _parent_slug("a--b") == "a")
    check("root has no parent slug", _parent_slug("engineering") is None)
    check("label split", _split_label("Engineering · Broadcasting")
          == ("Engineering", "Broadcasting"))
    check("no separator -> (None, whole)", _split_label("Engineering")
          == (None, "Engineering"))
    check("'&' is NOT a separator",
          _split_label("Business & Management Sciences · Business Studies")
          == ("Business & Management Sciences", "Business Studies"))
    check("fallback titlecase", titlecase_slug("science-and-technology")
          == "Science And Technology")


def test_single() -> None:
    print("\n2. single assignment")
    out = build_category_entries(rows("c-food"), BY_ID, BY_SLUG)
    check("one entry", len(out) == 1, str(out))
    check("parent from taxonomy", out[0]["parent"] == "Science & Technology", out[0]["parent"])
    check("leaf without parent", out[0]["leaf"] == "Food & Nutrition", out[0]["leaf"])
    check("not root", out[0]["is_root"] is False)


def test_d1422() -> None:
    print("\n3. D1422 - all three assignments")
    out = build_category_entries(rows("c-food", "c-ref", "c-vet"), BY_ID, BY_SLUG)
    check("three entries", len(out) == 3, str(len(out)))
    check("all slugs present",
          {c["slug"] for c in out} == {
              "science-and-technology--food-and-nutrition",
              "science-and-technology--veterinary-science",
              "social-sciences--reference",
          })
    parents = {c["parent"] for c in out}
    check("Science & Technology (with &)", "Science & Technology" in parents, str(parents))
    check("no 'Science And Technology'", "Science And Technology" not in parents)


def test_duplicates() -> None:
    print("\n4. duplicate join rows collapse")
    out = build_category_entries(rows("c-food", "c-food"), BY_ID, BY_SLUG)
    check("two identical rows -> one entry", len(out) == 1, str(out))


def test_root_and_child() -> None:
    print("\n5. root shelf alongside its own child")
    out = build_category_entries(rows("c-eng", "c-broad"), BY_ID, BY_SLUG)
    check("two entries", len(out) == 2)
    root = [c for c in out if c["is_root"]]
    child = [c for c in out if not c["is_root"]]
    check("root labelled 'Engineering'", bool(root) and root[0]["name"] == "Engineering")
    check("child leaf 'Broadcasting'", bool(child) and child[0]["leaf"] == "Broadcasting")
    check("child parent matches root name",
          bool(child) and child[0]["parent"] == "Engineering")


def test_empty() -> None:
    print("\n6. no assignments")
    check("empty rows -> []", build_category_entries([], BY_ID, BY_SLUG) == [])
    check("unknown category id skipped",
          build_category_entries(rows("nope"), BY_ID, BY_SLUG) == [])


def test_schema_shape() -> None:
    print("\n7. API response shape (BookCategoryOut / BookOut)")
    out = build_category_entries(rows("c-vet"), BY_ID, BY_SLUG)
    model = BookCategoryOut(**out[0])
    check("model accepts the entry", model.slug.endswith("veterinary-science"))
    check("leaf exposed", model.leaf == "Veterinary Science", str(model.leaf))
    check("parent_slug exposed", model.parent_slug == "science-and-technology")
    check("is_root exposed", model.is_root is False)

    book = BookOut(
        id="b1", slug="s", title="T", author="A", price_cents=100,
        category_id="c-vet", categories=[model],
    )
    dumped = book.model_dump()
    check("legacy category_id still present", dumped["category_id"] == "c-vet")
    check("categories serialised", len(dumped["categories"]) == 1)
    check("categories is a list of dicts", isinstance(dumped["categories"][0], dict))
    check("no silent field loss", set(dumped["categories"][0]) >=
          {"id", "name", "slug", "parent", "leaf", "parent_slug", "is_root"})


def test_taxonomy_never_titlecased() -> None:
    print("\n8. ampersand preserved everywhere")
    out = build_category_entries(rows("c-bus-studies"), BY_ID, BY_SLUG)
    check("parent has '&'", out[0]["parent"] == "Business & Management Sciences",
          out[0]["parent"])


def main() -> int:
    test_parent_helpers()
    test_single()
    test_d1422()
    test_duplicates()
    test_root_and_child()
    test_empty()
    test_schema_shape()
    test_taxonomy_never_titlecased()

    failed = [(l, d) for l, ok, d in results if not ok]
    print("\n" + "=" * 70)
    print(f"{len(results) - len(failed)} passed · {len(failed)} failed · {len(results)} checks")
    for label, detail in failed:
        print(f"  FAIL  {label}   [{detail}]")
    print("=" * 70)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
