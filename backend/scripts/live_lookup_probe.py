"""Live smoke test of the source lookup for a few ISBNs (read-only).

    python -m scripts.test_cover_import_parsers          # offline parsers
    python -m scripts.test_cover_import_parsers --skill  # + real Amazon lookups

The lookup mode really opens amazon.com with the ISBN, parses the product page
and downloads+validates the cover image *in memory*. It never uploads to
storage and never writes to `books`, so it is safe to run against production.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.cover_import.validate import clean_isbn, isbn10_from_isbn13, source_domain

CSV = Path(
    r"c:\Users\LENOVO\Downloads\WEBSITE LIST 04-11-2026-Sheet1,WEBSITE LIST 04-11-2026-Sheet2"
    r"\WEBSITE LIST 04-11-2026-Sheet1.csv"
)


async def live_lookup(isbns: list[str], domain: str) -> None:
    """Real Amazon: search the ISBN, open the product page, validate the cover."""
    from app.services.cover_import.amazon import AmazonReader
    from app.services.cover_import.http import client_for
    from app.services.cover_import.images import ImageRejected, validate_cover
    from app.services.cover_import.matching import InventoryBook, ProductListing, compare
    from app.services.cover_import.sheet import parse_upload
    import asyncio

    # Use the real titles from the client's stock sheet, as the job would.
    titles: dict[str, str] = {}
    sheet = parse_upload("stock.csv", CSV.read_bytes())
    for row in sheet.rows:
        titles.setdefault(clean_isbn(row.get("ISBN")) or "", row.get("TITLE") or "")

    limiter = client_for()
    reader = AmazonReader(domain=domain, limiter=limiter)
    for isbn in isbns:
        print(f"\n== {isbn} on {domain}")
        try:
            listings = await reader.search(isbn)
            print("  search listings:", len(listings))
            for listing in listings[:3]:
                print("   -", listing.asin, "|", listing.title[:70], "|", listing.image_url)
            if not listings:
                continue
            page = await reader.product(listings[0].asin)
        except Exception as exc:  # noqa: BLE001 — this is a diagnostic
            print("  source error:", type(exc).__name__, exc)
            continue
        print("  product:", page.title[:70])
        print("  isbn13:", page.isbn13, "isbn10:", page.isbn10, "|",
              page.publisher, "|", page.publication_date, "|", page.binding)
        book_title = titles.get(isbn, "")
        print("  stock-sheet title:", book_title[:70])
        verdict = compare(
            InventoryBook(isbn=isbn, title=book_title),
            ProductListing(
                title=page.title,
                author=page.author,
                publisher=page.publisher,
                year=page.publication_date,
                binding=page.binding,
                isbn13=page.isbn13,
                isbn10=page.isbn10,
            ),
        )
        print("  verdict:", verdict.level, verdict.reasons)
        if not page.image_candidates:
            print("  no image candidates")
            continue
        try:
            data = await limiter.get_bytes(page.image_candidates[0])
            image = validate_cover(data, page.image_candidates[0])
            print("  image OK:", f"{image.width}x{image.height}", image.content_type,
                  f"{image.bytes // 1024} KB", "aspect", image.aspect)
        except ImageRejected as exc:
            print("  image rejected:", exc)
        except Exception as exc:  # noqa: BLE001
            print("  image download failed:", exc)
        await asyncio.sleep(1)


def main() -> None:
    args = sys.argv[1:]
    if "--skill" in args:
        isbns = [clean_isbn(a) for a in args if a.replace(" ", "").isdigit()][:5]
        isbns = [i for i in isbns if i] or ["9781292219929"]
        for isbn in isbns:
            print(isbn, "-> isbn10", isbn10_from_isbn13(isbn))
        domain = "amazon.com"
        import asyncio

        asyncio.run(live_lookup(isbns, domain))
        return
    from scripts.test_cover_import_parsers import main as offline  # type: ignore

    offline()


if __name__ == "__main__":
    main()
