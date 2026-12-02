"""Quick offline check against the real stock sheet and captured Amazon HTML.

    python -m scripts.test_cover_import_parsers
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.cover_import.amazon import parse_product_page, parse_search_results
from app.services.cover_import.matching import InventoryBook, ProductListing, compare
from app.services.cover_import.sheet import parse_upload
from app.services.cover_import.validate import (
    isbn10_from_isbn13,
    source_domain,
    validate_row,
)

CSV = Path(
    r"c:\Users\LENOVO\Downloads\WEBSITE LIST 04-11-2026-Sheet1,WEBSITE LIST 04-11-2026-Sheet2"
    r"\WEBSITE LIST 04-11-2026-Sheet1.csv"
)
TMP = Path(__file__).resolve().parents[2] / ".tmp"


def main() -> None:
    raw = CSV.read_bytes()
    sheet = parse_upload(CSV.name, raw)
    print(f"rows={len(sheet.rows)} headers_ok={sheet.valid_headers} missing={sheet.missing_headers}")
    print(f"blank skipped={sheet.skipped_blank} extra={sheet.extra_headers}")

    first = sheet.rows[0]
    print("first row:", first.line_number, first.values)

    # CODE/ISBN must stay strings, leading digits intact.
    assert first.get("CODE") == "C8206", first.get("CODE")
    assert first.get("ISBN") == "9780470659434", first.get("ISBN")
    quoted = next(r for r in sheet.rows if "CITRUS MITES" in r.get("TITLE"))
    print("quoted title:", quoted.get("TITLE"))

    ok = invalid = 0
    for row in sheet.rows:
        issues = validate_row(row.values)
        if issues.ok:
            ok += 1
        else:
            invalid += 1
    print(f"valid={ok} invalid={invalid}")

    sample_invalid = [r for r in sheet.rows if not validate_row(r.values).ok][:3]
    for row in sample_invalid:
        print("  invalid:", row.get("CODE"), row.get("ISBN"), validate_row(row.values).join()[:120])

    print("isbn10(9781292219929):", isbn10_from_isbn13("9781292219929"))
    print("domain amazon.com:", source_domain("https://www.amazon.com/"))
    print("domain amazon.co.uk:", source_domain("https://www.amazon.co.uk/"))
    print("domain bad:", source_domain("http://127.0.0.1:8000/x"))
    print("domain scheme:", source_domain("file:///etc/passwd"))

    search_html = (TMP / "amazon_search.html").read_text(encoding="utf-8")
    listings = parse_search_results(search_html, "amazon.com")
    print("listings:", len(listings))
    for item in listings[:3]:
        print("  ", item.asin, "|", item.title[:60], "|", item.author[:30], "|", item.image_url)

    dp_html = (TMP / "amazon_dp.html").read_text(encoding="utf-8")
    page = parse_product_page(dp_html, "1292219920", "https://www.amazon.com/dp/1292219920")
    print("page:", page.asin, page.isbn13, page.isbn10, page.publisher, page.publication_date,
          page.edition, page.binding)
    print("title:", page.title)
    print("author:", page.author)
    print("image candidates:", page.image_candidates[:3])

    book = InventoryBook(
        title="TEXT CASES & MATERIALS ON CRIMINAL LAW",
        author="MACDONALD",
        publishers="PEARSON",
        year="2018",
        binding="PB",
        isbn="9781292219929",
    )
    verdict = compare(
        book,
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
    print("verdict:", verdict.level, verdict.reasons, verdict.checks)

    wrong = compare(book, ProductListing(title=page.title, isbn13="9781292219998"))
    print("mismatch verdict:", wrong.level, wrong.reasons)


if __name__ == "__main__":
    main()
