"""Offline tests for Phase 2: publisher relationships, tiers, HTTP 202 handling.

No network, no database. Run:

    python -m scripts.test_phase2_verification
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.cover_import.http import Sentiment, classify  # noqa: E402
from app.services.cover_import.matching import InventoryBook, ProductListing  # noqa: E402
from app.services.cover_import.publishers import (  # noqa: E402
    DIFFERENT,
    DISTRIBUTOR,
    IMPRINT,
    MISSING,
    SAME,
    UNKNOWN,
    classify_publisher,
    norm_publisher,
)
from app.services.cover_import.strict import (  # noqa: E402
    TIER_AUTO,
    TIER_REJECT,
    TIER_REVIEW,
    strict_verify,
)

results: list[tuple[str, bool, str]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    results.append((label, bool(ok), detail))
    print(("  ok   " if ok else "  FAIL ") + label + (f"   [{detail}]" if detail and not ok else ""))


def book(**kw) -> InventoryBook:
    base = {
        "title": "INTRODUCTION TO SOIL MECHANICS",
        "author": "BODO",
        "publishers": "WILEY",
        "year": "2013",
        "binding": "paperback",
        "isbn": "9780470659434",
    }
    base.update(kw)
    return InventoryBook(**base)


def listing(**kw) -> ProductListing:
    base = {
        "title": "Introduction to Soil Mechanics",
        "author": "Béla Bodó",
        "publisher": "Wiley-Blackwell",
        "year": "June 26, 2013",
        "binding": "",
        "isbn13": "9780470659434",
        "isbn10": "",
    }
    base.update(kw)
    return ProductListing(**base)


def test_publisher_relationships() -> None:
    print("\n1. every curated publisher relationship")
    cases = [
        ("WILEY", "Wiley-Blackwell", SAME),
        ("WILEY", "For Dummies", IMPRINT),
        ("WORLD SCIENTIFIC", "WSPC", SAME),
        ("TAYLOR & FRANCIS", "Routledge", IMPRINT),
        ("TAYLOR & FRANCIS", "CRC Press", IMPRINT),
        ("CRC PRESS", "Routledge", IMPRINT),
        ("DE GRUYTER PUBLISHING", "Birkhäuser", IMPRINT),
        ("BLOOMSBURY", "Fairchild Books", IMPRINT),
        ("PEARSON EDUCATION", "Peachpit Press", IMPRINT),
        ("SIMON & SCHUSTER", "Andrews McMeel", IMPRINT),
        ("AMAZON", "Skira", DISTRIBUTOR),
        ("NBN INTERNATIONAL", "Sendpoints", DISTRIBUTOR),
        ("PEARSON", "Bloomsbury", DIFFERENT),
        ("", "Wiley", MISSING),
        ("WILEY", "", MISSING),
        ("WILEY", "Storey Publishing, LLC", UNKNOWN),
        ("WILEY", "Oxford University Press", UNKNOWN),
        ("ALLIED", "Oxford University Press", UNKNOWN),
    ]
    for stock, source, expected in cases:
        got = classify_publisher(stock, source).kind
        check(f"{stock!r} vs {source!r} -> {expected}", got == expected, got)


def test_publisher_rule_is_reported() -> None:
    print("\n2. the applied rule is recorded (auditable)")
    m = classify_publisher("TAYLOR & FRANCIS", "Routledge")
    check("imprint rule names the group", "taylor-francis" in m.rule, m.rule)
    m2 = classify_publisher("WILEY", "Storey Publishing")
    check("unknown rule names both names", "STOREY" in m2.rule, m2.rule)
    check(
        "norm strips legal suffixes",
        norm_publisher("Storey Publishing, LLC") == "STOREY",
        norm_publisher("Storey Publishing, LLC"),
    )
    check("norm keeps CRC PRESS non-empty", norm_publisher("CRC Press") == "CRC PRESS",
          norm_publisher("CRC Press"))


def test_uncurated_never_tier1() -> None:
    print("\n3. an uncurated publisher can never reach Tier 1")
    r = strict_verify(book(), listing(publisher="Storey Publishing, LLC"))
    check("unknown publisher -> not verified", not r.verified, str(r.tier))
    check("unknown publisher -> Tier 2", r.tier == TIER_REVIEW, str(r.tier))
    check("tier reason names the publisher", "publisher unknown" in r.tier_reason, r.tier_reason)



def test_tier1() -> None:
    print("\n4. Tier 1 — safe automatic import")
    r = strict_verify(book(), listing())
    check("imprint publisher + missing binding -> Tier 1", r.tier == TIER_AUTO, str(r.tier))
    check("verified is True only for Tier 1", r.verified is True)
    check("publisher kind recorded", r.publisher_kind == SAME,
          f"{r.publisher_kind} ({r.publisher_rule})")

    r2 = strict_verify(book(), listing(publisher="Wiley"))
    check("exact publisher -> Tier 1", r2.tier == TIER_AUTO, str(r2.tier))

    r3 = strict_verify(book(publishers="AMAZON"), listing(publisher="Skira"))
    check("distributor on the stock row -> Tier 1", r3.tier == TIER_AUTO, str(r3.tier))

    r4 = strict_verify(book(), listing(binding="Paperback"))
    check("matching binding -> Tier 1", r4.tier == TIER_AUTO, str(r4.tier))


def test_isbn_equivalence() -> None:
    print("\n5. ISBN-10 / ISBN-13 equivalence")
    r = strict_verify(book(), listing(isbn13="", isbn10="0470659432"))
    check("ISBN-10 form of the same ISBN -> Tier 1", r.tier == TIER_AUTO, str(r.tier))
    r2 = strict_verify(book(), listing(isbn13="", isbn10="0470659430"))
    check("a different ISBN-10 -> Tier 3", r2.tier == TIER_REJECT, str(r2.tier))
    r3 = strict_verify(book(), listing(isbn13="9780470659435"))
    check("a different ISBN-13 -> Tier 3", r3.tier == TIER_REJECT, str(r3.tier))
    # Regression: an INVALID ISBN-13 must never convert into an ISBN-10 that
    # collides with the stock ISBN (it used to look like an exact match).
    check(
        "an invalid ISBN-13 does not alias the stock ISBN",
        not r3.verified and r3.checks.get("isbn") != "match",
        f"{r3.tier} {r3.checks.get('isbn')}",
    )


def test_tier3_contradictions() -> None:
    print("\n6. Tier 3 — genuine contradictions")
    cases = [
        ("different ISBN", book(), listing(isbn13="9780306406157")),
        ("different title", book(), listing(title="A COMPLETELY DIFFERENT BOOK")),
        ("different author", book(), listing(author="Someone Else Entirely")),
        ("binding conflict", book(binding="HB"), listing(binding="Paperback")),
        ("publisher conflict", book(publishers="PEARSON"), listing(publisher="Bloomsbury")),
        ("edition conflict",
         book(title="INTRODUCTION TO SOIL MECHANICS 2ND ED"),
         listing(title="INTRODUCTION TO SOIL MECHANICS 3RD ED")),
    ]
    for label, b, p in cases:
        r = strict_verify(b, p)
        check(f"{label} -> Tier 3", r.tier == TIER_REJECT, f"{r.tier} {r.tier_reason}")
        check(f"{label} -> never verified", not r.verified)


def test_tier2_gaps() -> None:
    print("\n7. Tier 2 — missing/uncertain metadata only")
    cases = [
        ("year gap", book(), listing(year="2004")),
        ("year missing at source", book(), listing(year="")),
        ("author missing at source", book(), listing(author="")),
        ("unknown publisher", book(), listing(publisher="Storey Publishing")),
        ("publisher missing at source", book(), listing(publisher="")),
    ]
    for label, b, p in cases:
        r = strict_verify(b, p)
        check(f"{label} -> Tier 2", r.tier == TIER_REVIEW, f"{r.tier} {r.tier_reason}")
        check(f"{label} -> never verified", not r.verified)


def test_shortened_title() -> None:
    print("\n8. shortened titles")
    r = strict_verify(book(), listing(title="Introduction to Soil Mechanics and Foundations"))
    check("shortened + ISBN + author -> Tier 1", r.tier == TIER_AUTO, f"{r.tier} {r.tier_reason}")
    r2 = strict_verify(book(), listing(title="Introduction to Soil Mechanics and Foundations", author=""))
    check("shortened without author -> Tier 2", r2.tier == TIER_REVIEW, str(r2.tier))


def test_missing_stock_metadata() -> None:
    print("\n9. stock row missing material fields")
    r = strict_verify(book(author=""), listing())
    check("stock has no author -> Tier 2 (not Tier 1)", r.tier == TIER_REVIEW, str(r.tier))
    check("verified False", not r.verified)


def test_http_202() -> None:
    print("\n10. HTTP 202 is a bot challenge, never content")
    for label, body in (
        ("empty body", ""),
        ("challenge markup", "<html>bm-verify=x</html>"),
        ("generic html", "<html>" + "x" * 5000 + "</html>"),
        ("robot check", "<html>Robot Check</html>"),
    ):
        check(f"202 + {label} -> BLOCKED",
              classify(202, {}, body) is Sentiment.BLOCKED,
              classify(202, {}, body).value)
    check("200 + real page -> OK", classify(200, {}, "<html>" + "x" * 5000 + "</html>") is Sentiment.OK)
    check("200 + captcha -> BLOCKED", classify(200, {}, "validateCaptcha") is Sentiment.BLOCKED)
    check("429 -> RATE_LIMITED", classify(429, {}, "") is Sentiment.RATE_LIMITED)
    check("404 -> ERROR", classify(404, {}, "") is Sentiment.ERROR)


def main() -> int:
    test_publisher_relationships()
    test_publisher_rule_is_reported()
    test_uncurated_never_tier1()
    test_tier1()
    test_isbn_equivalence()
    test_tier3_contradictions()
    test_tier2_gaps()
    test_shortened_title()
    test_missing_stock_metadata()
    test_http_202()

    failed = [(l, d) for l, ok, d in results if not ok]
    print("\n" + "=" * 70)
    print(f"{len(results) - len(failed)} passed · {len(failed)} failed · {len(results)} checks")
    for label, detail in failed:
        print(f"  FAIL  {label}   [{detail}]")
    print("=" * 70)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
