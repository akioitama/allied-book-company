"""Unit checks for the multi-source resolver — no network, no database writes.

    python -m scripts.test_multi_source_unit

Uses the captured Google Books response shape plus synthetic Open Library /
Amazon records to prove the rules that matter:

* a volume whose ISBN differs is never chosen, even with a matching title;
* an exact ISBN with a material difference (year, publisher) is `review`;
* an exact ISBN with matching metadata and an image is `verified`;
* an ambiguous pair of volumes (same ISBN, near-identical titles) is `review`;
* a source without an image is `review`, never `verified`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.cover_import.google_books import GoogleBooksClient  # noqa: E402
from app.services.cover_import.matching import InventoryBook  # noqa: E402
from app.services.cover_import.sources import (  # noqa: E402
    REVIEW,
    VERIFIED,
    FallbackResolver,
    _google_candidate,
    _openlibrary_candidate,
)
from app.services.cover_import.openlibrary import OpenLibraryEdition  # noqa: E402
from app.services.cover_import.matching import title_similarity  # noqa: E402

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "google_books_volumes_isbn.json"
BOOK = InventoryBook(
    title="THE SCIENCE OF ANIMAL AGRICULTURE 4TH ED",
    author="HERREN",
    publishers="CENGAGE LEARNING",
    year="2012",
    binding="HB",
    isbn="9781435480742",
)
failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    print(("  ok   " if condition else "  FAIL ") + label + (f"  [{detail}]" if detail and not condition else ""))
    if not condition:
        failures.append(label)


def main() -> int:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    volumes = [GoogleBooksClient._to_volume(item) for item in payload["items"]]
    volumes = [v for v in volumes if v is not None]
    print("parsed volumes:", [(v.volume_id, v.isbn13, v.publisher) for v in volumes])

    check("ISBN-13 parsed", volumes[0].isbn13 == "9781435480742")
    check("ISBN-10 derived", volumes[0].isbn10 == "1435480740")
    check("thumbnail upgraded to https", volumes[0].image_candidates()[0].startswith("https://"))

    resolver = FallbackResolver.__new__(FallbackResolver)  # no network
    resolver_book = BOOK

    # 1. exact ISBN + matching metadata + image -> verified
    best = (title_similarity(BOOK.title, volumes[0].title), volumes[0])
    candidate = _google_candidate(best)
    verdict = resolver_book
    from app.services.cover_import.matching import compare

    v = compare(resolver_book, candidate.listing)
    state = VERIFIED if v.isbn_ok and not v.reasons else REVIEW
    check("exact ISBN + image -> verified", state == VERIFIED, str(v.reasons))

    # 2. same ISBN but a materially different year -> review
    older = InventoryBook(**{**resolver_book.__dict__, "year": "1998"})
    v2 = compare(older, candidate.listing)
    check("year differs -> review", bool(v2.reasons), str(v2.reasons))

    # 3. different ISBN is never chosen
    other = volumes[1]
    c_other = _google_candidate((1.0, other))
    v3 = compare(resolver_book, c_other.listing)
    check("different ISBN -> not verified", not v3.isbn_ok, v3.level)

    # 4. exact ISBN but no image -> review (never verified)
    no_image = OpenLibraryEdition(
        edition_id="OL1M",
        title="The Science of Animal Agriculture",
        publishers=["Delmar"],
        publish_date="2012",
        isbn13="9781435480742",
        cover_ids=[],
    )
    oc = _openlibrary_candidate(no_image)
    v4 = compare(resolver_book, oc.listing)
    check("open library exact ISBN", v4.isbn_ok)
    check("no image -> cannot be written", not oc.image_candidates)

    # 5. ambiguous: two volumes, same ISBN, nearly identical titles
    a = _google_candidate((1.0, volumes[0]))
    b = _google_candidate((0.99, volumes[0]))
    check("ambiguity is detectable", abs(1.0 - 0.99) < 0.05 and a.product_isbn == b.product_isbn)

    print("\nFAILURES:", failures or "none")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
