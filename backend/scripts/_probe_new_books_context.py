"""Read-only context probe for the two meat-science books to be added.

    cd backend
    .venv\\Scripts\\python.exe -m scripts._probe_new_books_context

Prints (and writes `docs/.new-books-context.json`):

* catalogue size, and the highest CODE currently used per letter prefix;
* the Food & Nutrition shelf, its parent and how many books sit on it;
* every existing row whose title/author mentions meat / Masood / Issa Khan /
  Faisalabad, so duplicates and the publisher spelling can be seen;
* the subject/sub_subject casing used by the Nutrition rows.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app.services.cover_import.store import Store  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "docs" / ".new-books-context.json"
CODE_RE = re.compile(r"^([A-Z])(\d{4})$")


def norm(text: str | None) -> str:
    t = (text or "").upper().replace("&", " AND ")
    return re.sub(r"[^A-Z0-9 ]+", " ", t).strip()


async def all_books(store: Store) -> list[dict]:
    rows: list[dict] = []
    offset = 0
    while True:
        page = await store.select(
            "books",
            {
                "select": "id,slug,title,author,isbn,format,price_cents,stock,subject,"
                          "sub_subject,category_id,cover_image_url,cover_source,metadata",
                "order": "id",
                "limit": "1000",
                "offset": str(offset),
            },
            timeout=120,
        )
        rows.extend(page)
        if len(page) < 1000:
            return rows
        offset += len(page)


async def main() -> int:
    findings: dict = {}
    async with httpx.AsyncClient(timeout=120) as client:
        store = Store(client)
        rows = await all_books(store)
        findings["catalogue_rows"] = len(rows)

        # CODE allocation: highest numeric part per letter
        per_letter: dict[str, int] = {}
        codes: Counter = Counter()
        for row in rows:
            sku = str((row.get("metadata") or {}).get("sku") or "").strip().upper()
            if not sku:
                continue
            codes[sku] += 1
            m = CODE_RE.match(sku)
            if m:
                letter, num = m.group(1), int(m.group(2))
                per_letter[letter] = max(per_letter.get(letter, 0), num)
        findings["highest_code_per_letter"] = dict(sorted(per_letter.items()))
        findings["letter_prefixes_in_use"] = sorted(per_letter)
        findings["existing_codes_l"] = sorted(c for c in codes if c.startswith("L"))

        # Food & Nutrition shelf
        cat = await store.select(
            "categories",
            {"select": "*", "slug": "eq.science-and-technology--food-and-nutrition"},
        )
        findings["food_category"] = cat
        if cat:
            findings["food_category_book_count"] = sum(
                1 for r in rows if r.get("category_id") == cat[0]["id"]
            )
        findings["parent_category"] = await store.select(
            "categories", {"select": "id,slug,name", "slug": "eq.science-and-technology"}
        )
        all_cats = await store.select(
            "categories",
            {"select": "id,slug,name,is_active", "order": "slug", "limit": "400"},
        )
        findings["food_related_categories"] = [
            c for c in all_cats
            if any(k in (c.get("slug") or "") for k in ("food", "nutrition", "agri", "animal"))
        ]

        # casing actually used by the Nutrition shelf rows
        shelf_ids = [c["id"] for c in cat] if cat else []
        subjects: Counter = Counter()
        for row in rows:
            if row.get("category_id") in shelf_ids:
                subjects[(row.get("subject"), row.get("sub_subject"))] += 1
        findings["shelf_subject_casing"] = [
            {"subject": s, "sub_subject": ss, "count": n}
            for (s, ss), n in subjects.most_common(10)
        ]

        # duplicate / similarity lookups
        keywords = ("MEAT", "MASOOD", "ISSA", "FAISALABAD", "PROCESSING", "LABORATORY")

        def hits_of(row: dict) -> list[str]:
            words = set(norm(f"{row.get('title')} {row.get('author')}").split())
            return [kw for kw in keywords if kw in words]

        findings["similar_rows"] = [
            {
                "id": r["id"], "title": r.get("title"), "author": r.get("author"),
                "slug": r.get("slug"), "isbn": r.get("isbn"),
                "publisher": (r.get("metadata") or {}).get("publisher_name")
                             or (r.get("metadata") or {}).get("publisher"),
                "matched": hits_of(r),
            }
            for r in rows if hits_of(r)
        ]
        findings["meat_title_rows"] = [
            {"id": r["id"], "title": r.get("title"), "author": r.get("author")}
            for r in rows if "meat" in norm(r.get("title")).lower().split()
        ]
        findings["masood_author_rows"] = [
            {"id": r["id"], "title": r.get("title"), "author": r.get("author")}
            for r in rows if "MASOOD" in norm(r.get("author"))
        ]
        findings["issa_khan_rows"] = [
            {"id": r["id"], "title": r.get("title"), "author": r.get("author"),
             "slug": r.get("slug")}
            for r in rows if "ISSA" in norm(r.get("author"))
        ]
        findings["faisalabad_publishers"] = sorted({
            str((r.get("metadata") or {}).get("publisher_name")
                or (r.get("metadata") or {}).get("publisher") or "")
            for r in rows
            if "FAISALABAD" in json.dumps(r.get("metadata") or {}).upper()
        })

    OUT.write_text(json.dumps(findings, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(findings, indent=1, ensure_ascii=False)[:14000])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
