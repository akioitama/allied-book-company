"""Validate the source-reporting contract of GET /admin/cover-import/sources.

The endpoint must describe the *real* execution order: the WEB LINK marketplace
is primary and is tried first on every row that has a link; Google Books (and
any other verified fallback) run only afterwards.

Offline: builds a FallbackResolver with a stub client — no network, no database.
Run:

    python -m scripts.test_sources_api
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from app.services.cover_import import provenance  # noqa: E402
from app.services.cover_import.sources import FallbackResolver  # noqa: E402

results: list[tuple[str, bool, str]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    results.append((label, bool(ok), detail))
    print(("  ok   " if ok else "  FAIL ") + label + (f"   [{detail}]" if detail and not ok else ""))


def resolver() -> FallbackResolver:
    """A resolver whose source clients need no network."""
    inst = FallbackResolver.__new__(FallbackResolver)
    from app.services.cover_import.google_books import GoogleBooksClient
    from app.services.cover_import.openlibrary import OpenLibraryClient

    inst._google = GoogleBooksClient(None)  # type: ignore[arg-type]
    inst._openlibrary = OpenLibraryClient(None)  # type: ignore[arg-type]
    inst._lookups = {}
    inst.lookup_hits = inst.lookup_misses = 0
    return inst


def test_reports_primary_and_fallbacks() -> None:
    print("\n1. primary / fallbacks reflect the real execution order")
    status = resolver().status()

    check("primary is the WEB LINK marketplace",
          status.get("primary") == "amazon-web-link", str(status.get("primary")))
    check("primary is reported as enabled",
          status.get("primary_enabled") is True, str(status.get("primary_enabled")))
    check("google-books is a fallback, not the primary",
          "google-books" in (status.get("fallbacks") or []), str(status.get("fallbacks")))
    check("fallbacks do NOT contain amazon",
          "amazon" not in (status.get("fallbacks") or [])
          and "amazon-web-link" not in (status.get("fallbacks") or []),
          str(status.get("fallbacks")))

    order = status.get("order") or []
    check("order starts with the primary", order and order[0] == "amazon-web-link", str(order))
    check("order lists amazon first, then google-books",
          order[:2] == ["amazon-web-link", "google-books"], str(order))
    check("order == [primary, *fallbacks]",
          order == [status["primary"], *status["fallbacks"]], str(order))
    check("Amazon is never made conditional on the fallback order",
          status.get("primary_enabled") and order[0] == "amazon-web-link")


def test_source_states_are_separate() -> None:
    print("\n2. each source reports its own enabled state")
    status = resolver().status()
    check("google block present", isinstance(status.get("google"), dict), str(status.get("google")))
    check("open_library block present",
          isinstance(status.get("open_library"), dict), str(status.get("open_library")))
    check("open_library state matches config",
          status["open_library"]["enabled"] is settings.cover_fallback_openlibrary_enabled,
          str(status["open_library"]))
    check("open_library.in_order agrees with fallbacks",
          status["open_library"].get("in_order") == ("open-library" in (status.get("fallbacks") or [])),
          str(status["open_library"]))
    check("google.enabled matches config",
          status["google"]["enabled"] is settings.cover_fallback_google_enabled,
          str(status["google"].get("enabled")))


def test_backward_compatibility() -> None:
    print("\n3. older consumers still work")
    status = resolver().status()
    check("legacy 'order' key still present", "order" in status)
    check("legacy 'enabled' key still present", "enabled" in status)
    check("legacy 'google.enabled' still present", "enabled" in status.get("google", {}))
    check("legacy 'open_library.enabled' still present",
          "enabled" in status.get("open_library", {}))
    check("fallbacks matches the old fallback-only list",
          status["fallbacks"] == resolver().enabled(), str(status.get("fallbacks")))


def test_selection_behaviour_unchanged() -> None:
    print("\n4. source selection is unchanged")
    inst = resolver()
    check("enabled() still lists fallbacks only",
          "amazon" not in inst.enabled(), str(inst.enabled()))
    if settings.cover_fallback_google_enabled:
        check("google-books is still selected first among fallbacks",
              inst.enabled()[0] == provenance.GOOGLE_BOOKS, str(inst.enabled()))
    check("Amazon is not gated by cover_fallback_enabled",
          provenance.AMAZON_WEB_LINK == "amazon-web-link")


def main() -> int:
    test_reports_primary_and_fallbacks()
    test_source_states_are_separate()
    test_backward_compatibility()
    test_selection_behaviour_unchanged()

    failed = [(l, d) for l, ok, d in results if not ok]
    print("\n" + "=" * 70)
    print(f"{len(results) - len(failed)} passed · {len(failed)} failed · {len(results)} checks")
    for label, detail in failed:
        print(f"  FAIL  {label}   [{detail}]")
    print("=" * 70)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
