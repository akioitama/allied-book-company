"""Which source produced a cover, and where that source sits in the order.

The marketplace named in WEB LINK is always tried first; the rest are fallbacks
that must prove the same ISBN before their cover is used. `cover_source` on
`books` records the winning source so the report and the admin page can say
where every cover came from.
"""

from __future__ import annotations

AMAZON = "amazon"
GOOGLE_BOOKS = "google-books"
OPEN_LIBRARY = "open-library"
MANUAL = "manual"

# Identifier used by the sources endpoint for the primary (non-fallback) source:
# the marketplace product page named in the row's WEB LINK. Kept as its own
# string so the admin UI can say "amazon-web-link" without implying the
# fallback registry contains Amazon.
AMAZON_WEB_LINK = "amazon-web-link"

# Priority used by the fallback chain (lower runs first).
ORDER = {AMAZON: 10, GOOGLE_BOOKS: 20, OPEN_LIBRARY: 30, MANUAL: 90}

# Labels shown in the admin UI and the CSV report.
LABEL = {
    AMAZON: "Amazon",
    GOOGLE_BOOKS: "Google Books",
    OPEN_LIBRARY: "Open Library",
    MANUAL: "Manual upload",
}

# Value written to books.cover_source (kept compatible with the values the
# existing catalogue already uses: amazon-isbn / google / openlibrary).
COVER_SOURCE_VALUE = {
    AMAZON: "amazon-isbn",
    GOOGLE_BOOKS: "google-books",
    OPEN_LIBRARY: "open-library",
    MANUAL: "manual",
}

# Report groups (section 7 of the brief).
REPORT_GROUP = {
    AMAZON: "Amazon match",
    GOOGLE_BOOKS: "Google Books match",
    OPEN_LIBRARY: "Other-source match",
    MANUAL: "Manual cover",
}


def source_for_domain(domain: str | None) -> str:
    """Every marketplace host in WEB LINK is an Amazon marketplace."""
    return AMAZON


def cover_source_value(source: str) -> str:
    return COVER_SOURCE_VALUE.get(source, source)


def next_source_after(source: str, enabled: list[str]) -> str | None:
    """First enabled source with a higher priority than `source`."""
    rank = ORDER.get(source, 0)
    candidates = [s for s in enabled if ORDER.get(s, 0) > rank]
    return min(candidates, key=lambda s: ORDER.get(s, 0)) if candidates else None
