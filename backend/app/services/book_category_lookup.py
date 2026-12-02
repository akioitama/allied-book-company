"""Book categories for API responses: one batched query, no N+1.

`books.category_id` stays the single "primary" shelf for backward compatibility;
these helpers add every *additional* assignment stored in `book_categories` so a
book detail response can show all of them.

The taxonomy is flat: each `categories` row is a leaf whose slug encodes the
parent (`"science-and-technology--veterinary-science"`) and whose `name` is the
full label (`"Science & Technology · Veterinary Science"`). `parent_id` is never
set. The parent label is therefore taken from the parent's OWN category row, so
it reads "Science & Technology" — not the title-cased slug fragment
"Science And Technology", which disagreed with the rest of the storefront.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Optional

from app.core.supabase_client import get_supabase


def _parent_slug(slug: str) -> Optional[str]:
    """`"a--b"` -> `"a"`; a slug with no `--` is its own root (returns None)."""
    if not isinstance(slug, str) or "--" not in slug:
        return None
    return slug.split("--", 1)[0]


def _split_label(name: str) -> tuple[Optional[str], str]:
    """`"Parent · Leaf"` -> `("Parent", "Leaf")`; no separator -> `(None, name)`."""
    if not isinstance(name, str):
        return None, ""
    parent, sep, leaf = name.partition(" · ")
    if not sep:
        return None, name.strip()
    return parent.strip(), leaf.strip()


def titlecase_slug(slug: str) -> str:
    """Last-resort label when the parent row is missing from the taxonomy."""
    return " ".join(w.capitalize() for w in re.split(r"[-]", slug) if w)


def build_category_entries(
    rows: Iterable[dict[str, Any]],
    by_id: dict[str, dict[str, Any]],
    by_slug: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Pure: turn `book_categories` rows into API entries for ONE book.

    Deduplicates by category id and by slug so a duplicate join row can never
    surface the same shelf twice.
    """
    out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_slugs: set[str] = set()

    for r in rows:
        cid = r.get("category_id")
        if not cid or cid in seen_ids:
            continue
        cat = by_id.get(cid)
        if not cat:
            continue
        slug = cat.get("slug") or ""
        if not slug or slug in seen_slugs:
            continue
        seen_ids.add(cid)
        seen_slugs.add(slug)

        name = cat.get("name") or ""
        pslug = _parent_slug(slug)
        if pslug is None:
            parent, leaf, is_root = None, name, True
        else:
            parent_row = by_slug.get(pslug) or {}
            label_parent, label_leaf = _split_label(name)
            parent = (
                (parent_row.get("name") or "").strip()
                or label_parent
                or titlecase_slug(pslug)
            )
            leaf = label_leaf or name
            is_root = False

        out.append(
            {
                "id": cid,
                "name": name,
                "slug": slug,
                "parent": parent,
                "leaf": leaf,
                "parent_slug": pslug,
                "is_root": is_root,
            }
        )

    out.sort(key=lambda c: ((c["parent"] or "").lower(), c["leaf"].lower(), c["slug"]))
    return out


def rows_for_books(book_ids: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
    """`{book_id: [{category_id, ...}]}` for the given books, in two queries."""
    ids = [b for b in dict.fromkeys(book_ids) if b]
    if not ids:
        return {}
    supabase = get_supabase()
    if not supabase:
        return {}

    rows = (
        supabase.table("book_categories")
        .select("book_id,category_id")
        .in_("book_id", ids)
        .execute()
        .data
        or []
    )
    if not rows:
        return {}

    out: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        out.setdefault(r["book_id"], []).append(r)
    return out


def categories_for_books(book_ids: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
    """`{book_id: [{id, name, slug, parent, leaf, parent_slug, is_root}]}`.

    Three queries total regardless of how many books are passed: the
    assignments, the categories they point at, then the parent rows those
    categories reference. Books with no rows are simply absent.
    """
    per_book = rows_for_books(book_ids)
    if not per_book:
        return {}
    supabase = get_supabase()
    if not supabase:
        return {}

    cat_ids = list({r["category_id"] for rows in per_book.values() for r in rows})
    cats = (
        supabase.table("categories")
        .select("id,name,slug")
        .in_("id", cat_ids)
        .execute()
        .data
        or []
    )
    by_id = {c["id"]: c for c in cats}

    # Parent rows are usually not among this book's assignments, so look their
    # slugs up separately — one extra query, still constant per request.
    parent_slugs = [s for s in {_parent_slug(c.get("slug") or "") for c in cats} if s]
    by_slug: dict[str, dict[str, Any]] = {}
    if parent_slugs:
        parents = (
            supabase.table("categories")
            .select("name,slug")
            .in_("slug", parent_slugs)
            .execute()
            .data
            or []
        )
        by_slug = {p["slug"]: p for p in parents}

    return {
        bid: build_category_entries(rows, by_id, by_slug)
        for bid, rows in per_book.items()
    }



def attach_categories(books: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return the books with a `categories` array added (in place-compatible copy)."""
    if not books:
        return books
    mapping = categories_for_books([b.get("id") for b in books if b.get("id")])
    for b in books:
        b["categories"] = mapping.get(b.get("id"), [])
    return books


def book_with_categories(book: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """`attach_categories` for a single book."""
    if not book:
        return book
    mapping = categories_for_books([book.get("id")])
    book["categories"] = mapping.get(book.get("id"), [])
    return book
