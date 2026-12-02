"""Offline tests for Phase 6: Amazon ISBN-only discovery + per-job request cap.

No network, no database. Run:

    python -m scripts.test_phase6_amazon_isbn
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.cover_import.targets import (  # noqa: E402
    REASON_DEFAULT,
    REASON_LINK,
    REASON_LINK_ERROR,
    REASON_NO_ISBN,
    resolve_amazon_target,
)

results: list[tuple[str, bool, str]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    results.append((label, bool(ok), detail))
    print(("  ok   " if ok else "  FAIL ") + label + (f"   [{detail}]" if detail and not ok else ""))


GOOD = "9780470659434"      # checksum-valid
BAD = "9780470659435"       # fails the ISBN-13 check
run = asyncio.run


def test_resolution() -> None:
    print("\n1. Amazon source resolution")
    t = resolve_amazon_target("https://www.amazon.com/", GOOD)
    check("WEB LINK amazon.com -> that domain", t.domain == "amazon.com", str(t.domain))
    check("reason is web-link", t.reason == REASON_LINK, t.reason)

    t = resolve_amazon_target("https://www.amazon.co.uk/dp/B01", GOOD)
    check("WEB LINK amazon.co.uk -> that domain", t.domain == "amazon.co.uk", str(t.domain))

    t = resolve_amazon_target("", GOOD)
    check("empty WEB LINK + valid ISBN -> default domain", t.domain == "amazon.com", str(t.domain))
    check("reason is default-domain-isbn-search", t.reason == REASON_DEFAULT, t.reason)

    t = resolve_amazon_target(None, GOOD)
    check("None WEB LINK -> default domain", t.domain == "amazon.com", str(t.domain))

    t = resolve_amazon_target("", BAD)
    check("empty WEB LINK + INVALID ISBN -> no search", t.domain is None, str(t.domain))
    check("reason no-valid-isbn", t.reason == REASON_NO_ISBN, t.reason)

    t = resolve_amazon_target("", "")
    check("empty WEB LINK + missing ISBN -> no search", t.domain is None, str(t.domain))

    t = resolve_amazon_target("https://example.com/book", GOOD)
    check("non-Amazon host -> NEVER reinterpreted as Amazon", t.domain is None, str(t.domain))
    check("reason web-link-unsupported", t.reason == REASON_LINK_ERROR, t.reason)
    check("error explains the host", "example.com" in (t.error or ""), str(t.error))

    t = resolve_amazon_target("https://www.flipkart.com/x", GOOD)
    check("flipkart link -> not Amazon", t.domain is None, str(t.domain))

    t = resolve_amazon_target("https://www.amazon.com/", BAD)
    check("amazon link but invalid ISBN -> no search", t.domain is None, str(t.domain))



def test_cap() -> None:
    print("\n2. per-job Amazon request cap")
    from app.services.cover_import.runner import CoverImportRunner

    r = CoverImportRunner.__new__(CoverImportRunner)
    r.bind_amazon_cap("job-1", None)
    check("no cap -> always available", r.amazon_budget_available())
    for _ in range(500):
        r.note_amazon_request()
    check("no cap -> never exhausts", r.amazon_budget_available())

    r.bind_amazon_cap("job-1", 3)
    check("fresh cap starts available", r.amazon_budget_available())
    r.note_amazon_request()
    r.note_amazon_request()
    check("2 of 3 spent -> still available", r.amazon_budget_available())
    r.note_amazon_request()
    check("3 of 3 spent -> exhausted", not r.amazon_budget_available())
    r.bind_amazon_cap("job-2", 3)
    check("rebinding resets the per-job budget", r.amazon_budget_available())


def test_accounting() -> None:
    print("\n3. every Amazon request is counted (search, product, retries)")
    from app.services.cover_import.runner import CoverImportRunner
    import app.services.cover_import.runner as rmod

    calls = {"n": 0}

    class Reader:
        def __init__(self, *a, **k):
            pass

        async def search(self, isbn):
            calls["n"] += 1
            return []

        async def product(self, asin):
            calls["n"] += 1
            return None

    original = rmod.AmazonReader
    rmod.AmazonReader = Reader  # type: ignore[assignment]
    try:
        r = CoverImportRunner.__new__(CoverImportRunner)
        r.bind_amazon_cap("job-1", 10)
        r.limiter = SimpleNamespace()  # type: ignore[assignment]
        book = SimpleNamespace(title="T", author="A", publishers="P", year="2013",
                               binding="pb", isbn=GOOD)
        run(r._search("amazon.com", GOOD, book))
        check("search spends one unit", r._amazon_spent == 1, str(r._amazon_spent))
        check("limiter saw exactly one search", calls["n"] == 1, str(calls["n"]))
    finally:
        rmod.AmazonReader = original  # type: ignore[assignment]


def test_202() -> None:
    print("\n4. HTTP 202 is a bot challenge (never Not Found)")
    from app.services.cover_import.http import Sentiment, classify

    check("202 with empty body -> BLOCKED", classify(202, {}, "") is Sentiment.BLOCKED)
    check("202 with body -> BLOCKED", classify(202, {}, "<html>" + "x" * 4000) is Sentiment.BLOCKED)
    check("200 real page -> OK", classify(200, {}, "<html>" + "x" * 4000) is Sentiment.OK)


def test_protection() -> None:
    print("\n5. cover protection and tier write-prevention")
    from app.services.cover_import.runner import CoverImportRunner
    from app.services.cover_import.strict import is_amazon_cover

    check("amazon-isbn is protected", is_amazon_cover("amazon-isbn"))
    check("generated is not protected", not is_amazon_cover("generated"))

    r = CoverImportRunner.__new__(CoverImportRunner)
    strict_ok = SimpleNamespace(verified=True)
    ok_verdict = SimpleNamespace(isbn_ok=True)
    check(
        "a protected amazon cover is never auto-applied",
        not r._may_auto_apply({"verdict": ok_verdict,
                               "book_row": {"cover_source": "amazon-isbn"}}, strict_ok),
    )
    check(
        "a generated cover with a Tier-1 pass may be applied",
        r._may_auto_apply({"verdict": ok_verdict,
                           "book_row": {"cover_source": "generated"}}, strict_ok),
    )
    check(
        "Tier 2/3 (verified=False) never auto-applies",
        not r._may_auto_apply({"verdict": ok_verdict,
                               "book_row": {"cover_source": "generated"}},
                              SimpleNamespace(verified=False)),
    )
    check(
        "a non-ISBN-verified verdict never auto-applies",
        not r._may_auto_apply({"verdict": SimpleNamespace(isbn_ok=False),
                               "book_row": {"cover_source": "generated"}}, strict_ok),
    )


def main() -> int:
    test_resolution()
    test_cap()
    test_accounting()
    test_202()
    test_protection()

    failed = [(l, d) for l, ok, d in results if not ok]
    print("\n" + "=" * 70)
    print(f"{len(results) - len(failed)} passed · {len(failed)} failed · {len(results)} checks")
    for label, detail in failed:
        print(f"  FAIL  {label}   [{detail}]")
    print("=" * 70)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

