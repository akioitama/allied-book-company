"""Multi-source cover retrieval for one book, in priority order.

    Amazon.com (WEB LINK host)  →  Google Books  →  Open Library  →  manual

Each source is asked by ISBN only, and each result is checked with the same
ISBN-first comparer (`matching.compare`) the marketplace path uses. Nothing here
decides to write a cover: it returns the best *verified* candidate and the
runner's existing pipeline downloads, validates, uploads and updates — so all
sources share one verification and one storage path.

Rules kept intact (approved 2026-11-28):
* an exact ISBN is mandatory; a different ISBN is never accepted;
* a source that publishes only the main title (`Fruit Crops`) may match a fuller
  sheet title (`FRUIT CROPS DIAGNOSIS AND MANAGEMENT…`) **only** when the sheet
  title starts with the source's whole title phrase — and the trivially
  shortened title is never enough on its own: author, publisher, year and
  edition are still compared and any contradiction goes to review;
* several plausible candidates are returned as `review`, never `verified`;
* a source that is unavailable (no key, quota, block) is recorded and skipped —
  it is never silently replaced by a different marketplace;
* a work-level Open Library cover is never used automatically.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx

from app.core.config import settings
from app.services.cover_import import provenance
from app.services.cover_import.google_books import (
    GoogleBooksClient,
    GoogleBooksUnavailable,
    GoogleVolume,
)
from app.services.cover_import.matching import (
    TITLE_ONLY,
    InventoryBook,
    ProductListing,
    Verdict,
    compare,
    isbn_variants,
    title_similarity,
)
from app.services.cover_import.openlibrary import (
    OpenLibraryClient,
    OpenLibraryEdition,
    OpenLibraryUnavailable,
)
from app.services.cover_import.strict import (
    StrictResult,
    inventory_from_row,
    strict_verify,
)
from app.services.cover_import.text import snippet

logger = logging.getLogger(__name__)

VERIFIED = "verified"
REVIEW = "review"
NOT_FOUND = "not_found"
UNAVAILABLE = "unavailable"

# A Google volume is only considered the same book if the title is at least
# this close; below it the row is not marked "found" by that source.
_MIN_TITLE_SIMILARITY = 0.55
# Two volumes this close to each other are ambiguous → manual review.
_AMBIGUOUS_GAP = 0.05


@dataclass
class Candidate:
    """One book as a source describes it, ready for the shared comparer."""

    source: str
    via: str
    listing: ProductListing
    title: str = ""
    author: str = ""
    publisher: str = ""
    year: str = ""
    binding: str = ""
    product_isbn: str = ""
    product_url: str = ""
    image_candidates: list[str] = field(default_factory=list)
    record_id: str = ""
    # Descriptive title as the source lists it, plus the fuller manifest title
    # when the source only publishes the main title. The extra title is used for
    # comparison only (edition/year checks), never as a second identity.
    manuscript_title: str = ""
    # True only for a cover that belongs to this exact edition. A work-level
    # Open Library cover is `False` and can never be auto-applied.
    cover_is_edition_level: bool = True
    review_only_images: list[str] = field(default_factory=list)


@dataclass
class SourceOutcome:
    source: str
    state: str
    detail: str = ""
    verdict: Optional[Verdict] = None
    chosen: Optional[Candidate] = None
    considered: int = 0
    candidates: list[dict[str, Any]] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        return self.chosen is not None

    @property
    def label(self) -> str:
        return provenance.LABEL.get(self.source, self.source)


@dataclass
class LookupResult:
    """What the fallback chain found for one book (Amazon handled by the caller)."""

    outcomes: list[SourceOutcome] = field(default_factory=list)
    chosen: Optional[Candidate] = None
    verdict: Optional[Verdict] = None
    # The strict gate's own verdict on `chosen`; None means "not evaluated", which
    # the runner treats as "needs a human" rather than "safe to write".
    strict: Optional[StrictResult] = None

    @property
    def decision(self) -> str:
        """`verified` = safe to write without a human; anything else is `review`."""
        if not self.chosen or not self.verdict:
            return ""
        if not self.verdict.isbn_ok:
            return REVIEW
        if self.verdict.reasons:
            return REVIEW
        # An ISBN-clean match is still review-only unless the strict six-field
        # gate passed as well: missing metadata must never count as agreement.
        if self.strict is None or not self.strict.verified:
            return REVIEW
        return VERIFIED

    def tried(self) -> list[dict[str, Any]]:
        return [
            {
                "source": o.source,
                "label": o.label,
                "state": o.state,
                "detail": snippet(o.detail, 200),
                "considered": o.considered,
            }
            for o in self.outcomes
        ]

    def summary(self) -> str:
        parts = [f"{o.label}: {o.state}" for o in self.outcomes]
        return "; ".join(parts)

    def considered_volumes(self) -> list[dict[str, Any]]:
        """Every candidate any source returned for this ISBN (for the report).

        Used for traceability: the Google volume ids, titles, ISBNs and their
        title similarity as they were when the decision was made.
        """
        out: list[dict[str, Any]] = []
        for outcome in self.outcomes:
            for entry in outcome.candidates:
                row = dict(entry)
                row.setdefault("source", outcome.source)
                row["source_state"] = outcome.state
                out.append(row)
        return out[:12]


class FallbackResolver:
    """Ask the non-Amazon sources, in priority order, for one book."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._google = GoogleBooksClient(client)
        self._openlibrary = OpenLibraryClient(client)
        # In-run cache keyed by ISBN: duplicate CODE rows that share an ISBN reuse
        # one Google lookup. Only the *lookup* is shared — each row still runs its
        # own comparison, keeps its own candidate/status and its own approval.
        self._lookups: dict[str, list[GoogleVolume]] = {}
        self.lookup_hits = 0
        self.lookup_misses = 0
        # Optional job-level hooks (set by the runner): durable quota counter,
        # budget check and cool-down persistence. See `quota_state`.
        self.on_request: Optional[Any] = None
        self.check_budget: Optional[Any] = None
        self.on_cooldown: Optional[Any] = None

    def clear_cache(self) -> None:
        """Start a fresh job with an empty lookup cache."""
        self._lookups.clear()
        self.lookup_hits = self.lookup_misses = 0

    def cache_stats(self) -> dict[str, int]:
        """Lookups served from cache vs actually sent to Google this run."""
        return {
            "entries": len(self._lookups),
            "hits": self.lookup_hits,
            "misses": self.lookup_misses,
        }

    # -- enabled sources -------------------------------------------------
    def enabled(self) -> list[str]:
        sources: list[str] = []
        if settings.cover_fallback_google_enabled:
            sources.append(provenance.GOOGLE_BOOKS)
        if settings.cover_fallback_openlibrary_enabled:
            sources.append(provenance.OPEN_LIBRARY)
        return sources

    def status(self) -> dict[str, Any]:
        """Describe the *real* execution order, not just the fallback chain.

        `order` used to list only the fallbacks, which read as "these are the
        only sources contacted". That is wrong: the WEB LINK marketplace
        (Amazon) is always tried first for any row that has a WEB LINK, and it
        is not part of the fallback registry. The response therefore names it
        explicitly as `primary`, keeps the fallback chain in `fallbacks`, and
        keeps `order` (= primary + fallbacks) for older consumers.
        """
        fallbacks = self.enabled()
        primary = provenance.AMAZON_WEB_LINK
        return {
            "enabled": bool(settings.cover_fallback_enabled),
            # The source tried first on every row that carries a WEB LINK.
            "primary": primary,
            "primary_enabled": True,
            # The verified fallbacks, in the order they are tried after Amazon.
            "fallbacks": fallbacks,
            # amazon-first, then every enabled fallback — the true contact order.
            "order": [primary, *fallbacks],
            "google": {
                "enabled": settings.cover_fallback_google_enabled,
                "key_configured": self._google.configured,
                "quota_exhausted": self._google.quota_exhausted,
                "cool_down_seconds": self._google.cool_down_remaining(),
            },
            "open_library": {
                "enabled": settings.cover_fallback_openlibrary_enabled,
                "in_order": provenance.OPEN_LIBRARY in fallbacks,
            },
        }

    # -- main entry ------------------------------------------------------
    async def resolve(
        self, book: InventoryBook, isbn: str, *, exclude_amazon_cover: bool = False
    ) -> LookupResult:
        """Try each enabled source until one yields a *verified* ISBN match.

        `exclude_amazon_cover=True` drops candidates whose source is the
        marketplace. The job passes it when the live book already carries a
        marketplace cover: the row is still searched (so the report can say what
        else exists), but a marketplace candidate is not offered as a replacement.
        """
        result = LookupResult()
        if not settings.cover_fallback_enabled:
            return result

        for source in self.enabled():
            if source == provenance.GOOGLE_BOOKS:
                outcome = await self._google_outcome(book, isbn)
            elif source == provenance.OPEN_LIBRARY:
                outcome = await self._openlibrary_outcome(book, isbn)
            else:  # pragma: no cover - registry only lists known sources
                continue
            result.outcomes.append(outcome)
            # A marketplace candidate is never offered as a replacement for a
            # cover that already came from the marketplace.
            if exclude_amazon_cover and outcome.source == provenance.AMAZON and outcome.chosen:
                continue

            if outcome.state == VERIFIED and outcome.chosen:
                result.chosen = outcome.chosen
                result.verdict = outcome.verdict
                result.strict = _strict_for(book, outcome.chosen)
                if result.strict.verified:
                    return result
                # The lenient comparer was happy but the strict gate is not:
                # remember the candidate (for the review queue) and keep asking.
                if result.decision == REVIEW:
                    continue
                return result
            if outcome.state == REVIEW and outcome.chosen and result.chosen is None:
                # Remember the first ambiguous candidate, but keep asking: a
                # later source may still prove the ISBN exactly.
                result.chosen = outcome.chosen
                result.verdict = outcome.verdict
                result.strict = _strict_for(book, outcome.chosen)
        return result

    # -- Google Books ----------------------------------------------------
    async def _google_outcome(self, book: InventoryBook, isbn: str) -> SourceOutcome:
        """Google Books for one ISBN, memoised per run.

        Only the *lookup* is cached: which volumes Google returned for this ISBN.
        The title/field comparison is redone for every caller, so two CODEs that
        share an ISBN each get their own verdict, candidate and review state.
        """
        source = provenance.GOOGLE_BOOKS
        key = str(isbn or "").strip()
        volumes = self._lookups.get(key)
        if volumes is not None:
            self.lookup_hits += 1
        else:
            self.lookup_misses += 1
            try:
                volumes = await self._google.by_isbn(
                    isbn,
                    on_request=getattr(self, "on_request", None),
                    check_budget=getattr(self, "check_budget", None),
                    on_cooldown=getattr(self, "on_cooldown", None),
                )
            except GoogleBooksUnavailable as exc:
                # A failure is not cached: the next row (or retry) tries again.
                return SourceOutcome(source, UNAVAILABLE, detail=str(exc))
            self._lookups[key] = volumes
        return self._google_verdict(book, isbn, volumes)

    def _google_verdict(
        self, book: InventoryBook, isbn: str, volumes: list[GoogleVolume]
    ) -> SourceOutcome:
        source = provenance.GOOGLE_BOOKS
        matching = [v for v in volumes if _isbn_matches(isbn, v.isbn13, v.isbn10)]
        if not matching:
            return SourceOutcome(
                source,
                NOT_FOUND,
                detail=(
                    "No Google Books volume carries this ISBN"
                    if volumes
                    else "Google Books has no volume for this ISBN"
                ),
                considered=len(volumes),
            )

        scored = sorted(
            ((title_similarity(book.title, v.title), v) for v in matching),
            key=lambda pair: pair[0],
            reverse=True,
        )
        candidates = [
            {
                "source": source,
                "volume": v.volume_id,
                "title": v.title,
                "publisher": v.publisher,
                "published": v.published_date,
                "isbn": v.isbn13 or v.isbn10,
                "title_similarity": round(similarity, 3),
            }
            for similarity, v in scored[:6]
        ]
        best_similarity, best = scored[0]
        outcome = SourceOutcome(
            source, NOT_FOUND, considered=len(volumes), candidates=candidates
        )

        if best_similarity < _MIN_TITLE_SIMILARITY:
            outcome.detail = (
                "A volume with this ISBN exists but its title does not match "
                f"(similarity {best_similarity:.0%})"
            )
            return outcome

        candidate = _google_candidate(scored[0], best.manuscript_title)
        verdict = _verdict_for(book, candidate)
        outcome.chosen = candidate
        outcome.verdict = verdict

        if not candidate.cover_is_edition_level:
            outcome.state = REVIEW
            outcome.detail = "Only a work-level cover was offered — review only, never automatic"
            return outcome
        if len(scored) > 1 and scored[1][0] >= best_similarity - _AMBIGUOUS_GAP:
            outcome.state = REVIEW
            outcome.detail = (
                f"{len(scored)} Google Books volumes carry this ISBN and their titles "
                "are too close to call"
            )
            return outcome
        if not candidate.image_candidates:
            outcome.state = REVIEW
            outcome.detail = "Google Books has the book but no cover image for it"
            return outcome
        outcome.state = VERIFIED if verdict.isbn_ok and not verdict.reasons else REVIEW
        outcome.detail = f"Google Books volume {best.volume_id}"
        return outcome

    # -- Open Library ----------------------------------------------------
    async def _openlibrary_outcome(self, book: InventoryBook, isbn: str) -> SourceOutcome:
        source = provenance.OPEN_LIBRARY
        try:
            edition = await self._openlibrary.by_isbn(isbn)
        except OpenLibraryUnavailable as exc:
            return SourceOutcome(source, UNAVAILABLE, detail=str(exc))
        if edition is None:
            return SourceOutcome(
                source, NOT_FOUND, detail="Open Library has no edition for this ISBN"
            )
        if not _isbn_matches(isbn, edition.isbn13, edition.isbn10):
            return SourceOutcome(
                source,
                NOT_FOUND,
                detail="The Open Library edition does not list this ISBN",
                considered=1,
            )

        candidate = _openlibrary_candidate(edition)
        verdict = _verdict_for(book, candidate)
        outcome = SourceOutcome(source, NOT_FOUND, considered=1, candidates=[
            {
                "source": source,
                "edition": edition.edition_id,
                "title": candidate.title,
                "publisher": candidate.publisher,
                "published": candidate.year,
                "isbn": candidate.product_isbn,
            }
        ])
        manuscript = _openlibrary_manuscript_title(edition)
        candidate.manuscript_title = manuscript
        similarity = title_similarity(
            book.title, manuscript or candidate.title
        )
        if similarity < _MIN_TITLE_SIMILARITY:
            outcome.detail = (
                f"The Open Library title does not match (similarity {similarity:.0%})"
            )
            return outcome
        outcome.chosen = candidate
        outcome.verdict = verdict
        if not candidate.image_candidates:
            if edition.work_cover_ids:
                outcome.state = REVIEW
                outcome.detail = (
                    "Open Library has no cover for this edition; a work-level cover exists "
                    "but may belong to another edition — review only"
                )
            else:
                outcome.state = REVIEW
                outcome.detail = "Open Library has the edition but no cover image"
            return outcome
        outcome.state = VERIFIED if verdict.isbn_ok and not verdict.reasons else REVIEW
        outcome.detail = f"Open Library edition {edition.edition_id}"
        return outcome


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _isbn_matches(wanted: str, *offered: Optional[str]) -> bool:
    """Same 13↔10 aware comparison the marketplace path uses."""
    return bool(isbn_variants(wanted) & isbn_variants(*offered))


def _strict_for(book: InventoryBook, candidate: Candidate) -> StrictResult:
    """Run the six-field gate on the candidate exactly as the runner will see it."""
    return strict_verify(book, _strict_listing(candidate))


def book_from_item(item: dict) -> InventoryBook:
    """The stock-sheet row of a job item, as the comparer's input."""
    return InventoryBook(
        title=item.get("title") or "",
        author=item.get("author") or "",
        publishers=item.get("publishers") or "",
        year=item.get("year") or "",
        binding=item.get("binding") or "",
        isbn=item.get("isbn") or "",
    )


def book_from_live(row: dict) -> InventoryBook:
    """A live `books` row: `format` is the binding, publisher/year live in metadata."""
    value = dict(row or {})
    metadata = value.get("metadata") if isinstance(value.get("metadata"), dict) else {}
    return InventoryBook(
        title=value.get("title") or "",
        author=value.get("author") or "",
        publishers=value.get("publishers") or metadata.get("publisher_name") or "",
        year=str(value.get("year") or value.get("publish_year") or ""),
        binding=value.get("binding") or value.get("format") or "",
        isbn=value.get("isbn") or value.get("isbn13") or "",
    )


def _strict_listing(candidate: Candidate) -> ProductListing:
    """The source listing as the strict gate must read it.

    The title is the one the SOURCE published (`candidate.title`) — not the
    resolver's `manuscript_title` join, which would make a shortened source
    title look complete and defeat the "no shortened title" rule.
    """
    listing = candidate.listing
    if candidate.title and candidate.title != listing.title:
        listing = ProductListing(
            title=candidate.title,
            author=listing.author,
            publisher=listing.publisher,
            year=listing.year,
            binding=listing.binding,
            isbn13=listing.isbn13,
            isbn10=listing.isbn10,
        )
    return listing


def _verdict_for(book: InventoryBook, candidate: Candidate) -> Verdict:
    """Compare with the fullest title the source publishes.

    The extra title is used only to read the edition/year correctly (e.g. a
    subtitle carrying "3rd ed"); it never creates a second identity, because
    the ISBN check has already run on the same record.
    """
    listing = candidate.listing
    if candidate.manuscript_title and candidate.manuscript_title != listing.title:
        listing = ProductListing(
            title=candidate.manuscript_title,
            author=listing.author,
            publisher=listing.publisher,
            year=listing.year,
            binding=listing.binding,
            isbn13=listing.isbn13,
            isbn10=listing.isbn10,
        )
    return compare(book, listing)


def _google_candidate(
    scored: tuple[float, GoogleVolume], manuscript_title: str = ""
) -> Candidate:
    volume: GoogleVolume = scored[1]
    return Candidate(
        source=provenance.GOOGLE_BOOKS,
        via="google-books-isbn",
        record_id=volume.volume_id,
        title=volume.title,
        author=volume.author_text,
        publisher=volume.publisher,
        year=volume.published_date,
        product_isbn=volume.isbn13 or volume.isbn10,
        product_url=(
            f"https://books.google.com/books?id={volume.volume_id}" if volume.volume_id else ""
        ),
        image_candidates=volume.image_candidates(),
        manuscript_title=manuscript_title,
        listing=ProductListing(
            title=volume.title,
            author=volume.author_text,
            publisher=volume.publisher,
            year=volume.published_date,
            isbn13=volume.isbn13,
            isbn10=volume.isbn10,
        ),
    )


def _openlibrary_candidate(edition: OpenLibraryEdition) -> Candidate:
    return Candidate(
        source=provenance.OPEN_LIBRARY,
        via="openlibrary-isbn",
        record_id=edition.edition_id,
        title=edition.title,
        publisher=edition.publisher_text,
        year=edition.publish_date,
        product_isbn=edition.isbn13 or edition.isbn10,
        product_url=(
            f"https://openlibrary.org/books/{edition.edition_id}" if edition.edition_id else ""
        ),
        image_candidates=edition.image_candidates(),
        manuscript_title=_openlibrary_manuscript_title(edition),
        cover_is_edition_level=True,
        review_only_images=edition.work_candidates(),
        listing=ProductListing(
            title=edition.title,
            publisher=edition.publisher_text,
            year=edition.publish_date,
            isbn13=edition.isbn13,
            isbn10=edition.isbn10,
        ),
    )


def _openlibrary_manuscript_title(edition: OpenLibraryEdition) -> str:
    """Edition title, extended with the subtitle when Open Library has one."""
    if edition.subtitle and edition.subtitle.lower() not in edition.title.lower():
        return f"{edition.title}: {edition.subtitle}"
    return edition.title
