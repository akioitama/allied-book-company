"""Run one CSV row through the whole journey.

    Pending → Validating → Searching Source → Match Found → ISBN Verified
            → Image Downloaded → Image Uploaded → Database Updated
    or      → Needs Manual Review / Not Found / Failed

Stages are appended to the item's `history` (timestamped) and the current
`status`/`stage_detail` is patched after each step, so the admin page can
follow a job live and a resumed job never redoes finished work.

Nothing is written to `books` unless the image was downloaded, validated,
uploaded to `book-covers`, and the uploaded URL was read back successfully.
When any step fails the row keeps its existing cover.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Optional

from app.core.config import settings
from app.services.cover_import import provenance, quota_state, statuses
from app.services.cover_import.amazon import AmazonReader, Listing, SourceBlocked
from app.services.cover_import.google_books import GoogleBooksUnavailable
from app.services.cover_import.google_locator import (
    GoogleUnavailable,
    LocatedProduct,
    locate_on_google,
)
from app.services.cover_import.http import RateLimiter
from app.services.cover_import.images import CoverImage, ImageRejected, validate_cover
from app.services.cover_import.matching import (
    TITLE_ONLY,
    InventoryBook,
    ProductListing,
    compare,
    title_similarity,
)
from app.services.cover_import.sources import FallbackResolver, LookupResult, UNAVAILABLE
from app.services.cover_import.store import Store, StoreError
from app.services.cover_import.targets import resolve_amazon_target
from app.services.cover_import.strict import (
    StrictResult,
    is_amazon_cover,
    strict_verify,
    strict_verify_from_row,
)
from app.services.cover_import.text import snippet
from app.services.cover_import.validate import (
    clean_code,
    clean_isbn,
    isbn10_from_isbn13,
    source_domain,
)
from app.services.cover_pipeline import (
    CoverHit,
    ensure_bucket,
    storage_object_exists,
    upload_cover_object,
)

logger = logging.getLogger(__name__)

COVER_SOURCE_TAG = "amazon-isbn"
MAX_TITLE_CHARS = 512
# How many times a row may be deferred because a source was unavailable before it
# is handed to a human instead (prevents an endless Pending loop).
MAX_DEFERRALS = 3


def _safe_key(value: Optional[str]) -> str:
    """Only `A-Z0-9-_` in storage keys (`J4235_9781292219929.jpg`)."""
    return re.sub(r"[^A-Za-z0-9\-]+", "-", (value or "").strip()).strip("-") or "unknown"


def _cover_source_for(source: str) -> str:
    """`books.cover_source` value for a provenance source key."""
    return provenance.cover_source_value(source)


def strict_listing(candidate) -> "ProductListing":
    """The source listing as the strict gate must read it.

    The title is the one the SOURCE publishes (`candidate.title`), not the
    resolver's `manuscript_title` join — otherwise a source that publishes only
    the main title would look complete and slip past the "no shortened title"
    rule. Author, publisher, year and binding come from the same record.
    """
    return ProductListing(
        title=candidate.title or candidate.manuscript_title or "",
        author=candidate.author,
        publisher=candidate.publisher,
        year=candidate.year,
        binding=candidate.binding,
        isbn13=candidate.product_isbn,
        isbn10="",
    )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clip(value: Optional[str], limit: int = 1000) -> Optional[str]:
    if value is None:
        return None
    text = str(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."


@dataclass
class RowOutcome:
    """What the runner decided for one row (mirrors the item row)."""

    status: str
    detail: Optional[str] = None
    error: Optional[str] = None


@dataclass
class Attempt:
    """Everything gathered from the source platform before a decision."""

    domain: str
    via: str = ""
    listing: Optional[Listing] = None
    page: Optional[Any] = None
    listing_verdict: Any = None
    page_verdict: Any = None
    candidates: list[dict[str, Any]] = field(default_factory=list)
    blocked: Optional[str] = None
    error: Optional[str] = None
    note: str = ""
    ambiguous: bool = False


class CoverImportRunner:
    """Stateless per row; the store and the marketplace limiter are shared."""

    def __init__(self, store: Store, limiter: RateLimiter) -> None:
        self.store = store
        self.limiter = limiter
        self._resolver: Optional[FallbackResolver] = None
        # Durable Google quota/cooldown mirror for the bound job (see
        # `bind_google_quota`); empty until a job binds it.
        self._quota: dict[str, Any] = {}
        self._quota_job_id: Optional[str] = None
        # Optional per-job Google request cap (from the job's params) and how
        # many this worker instance has itself spent.
        self._quota_job_limit: Optional[int] = None
        self._quota_job_spent: int = 0
        # Optional per-job Amazon request cap, mirroring the Google one.
        # Amazon has no shared daily counter, so the cap is per job and kept in
        # memory; `bind_amazon_cap` sets it when a job starts.
        self._amazon_cap: Optional[int] = None
        self._amazon_spent: int = 0
        # True for jobs started now: row processing also tries the verified
        # fallbacks (Google Books / Open Library) after the marketplace.
        # Jobs already running keep the behaviour they started with.
        self._multi_source = bool(settings.cover_fallback_enabled)

    @property
    def resolver(self) -> FallbackResolver:
        """Google Books / Open Library lookups, created on first use."""
        if self._resolver is None:
            self._resolver = FallbackResolver(self.store.http_client())
        return self._resolver

    def bind_google_quota(self, job_id: str, job_limit: Optional[int] = None) -> None:
        """Attach the **shared** Google quota/cooldown state to this job.

        Every Google request is reserved atomically against the application-wide
        daily counter (`cover_import_quota_daily`) *before* it leaves, so all
        jobs together never exceed `GOOGLE_BOOKS_DAILY_LIMIT` for the quota day.
        The budget is re-checked before every attempt (retries included), and a
        429 cool-down is persisted so a restarted worker honours it.

        `job_limit` adds an optional **per-job** request cap on top of the shared
        daily budget (e.g. "this batch may spend at most 500). It can only ever
        lower the ceiling: the effective limit passed to the RPC is
        `min(shared remaining, daily limit)`, and this job stops asking once it
        has itself spent `job_limit` requests. Exhaustion defers the row — it is
        never reported as not-found.

        The job id is recorded on the usage rows for audit; it no longer owns a
        private allowance. Historical `params.google_quota` blobs are untouched.
        """
        resolver = self.resolver
        self._quota_job_id = job_id
        self._quota: dict[str, Any] = {}
        self._quota_job_limit = job_limit
        self._quota_job_spent = 0

        async def _reload() -> dict[str, Any]:
            row = await self.store.get_quota_daily(day=quota_state.quota_date())
            self._quota = quota_state.state_from_day_row(row)
            return self._quota

        async def check_budget() -> None:
            # Re-read the shared counter so work done by another job counts too.
            state = await _reload()
            left = quota_state.cooled_down(state)
            if left:
                raise GoogleBooksUnavailable(
                    f"Google Books cool-down still active ({left}s left)"
                )
            if quota_state.exhausted(state):
                raise GoogleBooksUnavailable(
                    f"Google Books daily limit reached ({state['requests']}/{state['limit']} "
                    f"for {state['counted_on']}) — request deferred, not a not-found"
                )
            if job_limit is not None and self._quota_job_spent >= job_limit:
                raise GoogleBooksUnavailable(
                    f"Google Books batch cap reached for this job "
                    f"({self._quota_job_spent}/{job_limit}) — request deferred, "
                    "remaining rows stay Pending for a later resume"
                )

        async def on_request(count: int = 1) -> None:
            # Atomic reservation: the database decides how much is left, so two
            # workers can never both spend the final request.
            day = quota_state.quota_date()
            row = await self.store.reserve_google_quota(
                day=day,
                amount=max(1, int(count)),
                limit=int(settings.google_books_daily_limit),
                job_id=job_id,
            )
            self._quota = quota_state.state_from_day_row(row)
            if int((row or {}).get("granted") or 0) < max(1, int(count)):
                raise GoogleBooksUnavailable(
                    f"Google Books daily limit reached ({self._quota['requests']}/"
                    f"{self._quota['limit']} for {day}) — request deferred, not a not-found"
                )
            self._quota_job_spent += max(1, int(count))

        async def on_cooldown(seconds: float) -> None:
            moment = datetime.now(timezone.utc)
            until = moment + timedelta(seconds=max(0.0, seconds))
            self._quota = quota_state.with_cooldown(self._quota, seconds, moment)
            await self.store.set_google_quota_cooldown(
                day=quota_state.quota_date(moment),
                until=until.isoformat(timespec="seconds"),
            )

        resolver.check_budget = check_budget
        resolver.on_request = on_request
        resolver.on_cooldown = on_cooldown

    def bind_amazon_cap(self, job_id: str, job_limit: Optional[int] = None) -> None:
        """Attach an optional per-job Amazon request cap.

        Amazon has no shared daily counter (unlike Google), so this is a simple
        per-job budget held by the worker. Every outgoing Amazon HTTP request —
        the search and every product page — spends one unit. Reaching the cap
        DEFERS the remaining rows (they stay Pending for a resumed run); it is
        never reported as "Not Found".

        The limiter still enforces one-request-at-a-time pacing and host
        cool-downs, so the cap can only ever *reduce* request volume.
        """
        self._amazon_cap = int(job_limit) if job_limit else None
        self._amazon_spent = 0

    def amazon_budget_available(self) -> bool:
        """True when this job may still make an Amazon request."""
        cap = getattr(self, "_amazon_cap", None)
        if cap is None:
            return True
        return getattr(self, "_amazon_spent", 0) < cap

    def note_amazon_request(self, count: int = 1) -> None:
        """Record `count` outgoing Amazon requests against the job's cap."""
        self._amazon_spent = getattr(self, "_amazon_spent", 0) + max(1, int(count))

    def _effective_only_missing_amazon(self, job_params: dict) -> bool:
        """Whether rows whose cover came from the marketplace are skipped.

        When the Google fallback runs, no row may be dropped before it is
        searched: `only_missing_amazon` would skip every book whose cover came
        from the marketplace (including the 1,335 verified imports) and those
        rows would never leave the pass untouched. The per-row protection lives
        in `fetch_and_apply`, which refuses to replace a marketplace cover at
        write time, so the flag cannot exclude anything from the search.
        """
        if bool(getattr(self, "_multi_source", False)):
            return False
        return bool(job_params.get("only_missing_amazon", True))

    # ------------------------------------------------------------------
    # item bookkeeping
    # ------------------------------------------------------------------
    async def _update_item(self, item_id: str, **patch: Any) -> None:
        patch.setdefault("updated_at", _now())
        await self.store.patch("amazon_isbn_items", {"id": f"eq.{item_id}"}, patch)

    async def _stage(self, item: dict, status: str, detail: str = "", **extra: Any) -> None:
        """Record a stage on the item (status + detail + history)."""
        history = list(item.get("history") or [])
        history.append({"at": _now(), "status": status, "detail": _clip(detail, 500)})
        item["status"] = status
        item["stage_detail"] = _clip(detail, 500)
        item["history"] = history[-80:]
        await self._update_item(
            item["id"],
            status=status,
            stage_detail=item["stage_detail"],
            history=item["history"],
            **extra,
        )

    # ------------------------------------------------------------------
    # source lookup
    # ------------------------------------------------------------------
    async def _search(self, domain: str, isbn: str, book: InventoryBook) -> Attempt:
        """Find the listing for `isbn` in Amazon's own search results.

        A search page for a 13-digit ISBN normally returns a single product.
        When it returns several we never just take the first one: the listing
        is only used when exactly one result has a clearly matching title;
        otherwise the attempt is marked ambiguous and the caller flags the row.
        """
        attempt = Attempt(domain=domain, via="amazon-search")
        reader = AmazonReader(domain=domain, limiter=self.limiter)
        # One search request spends one unit of the job's Amazon budget.
        self.note_amazon_request()
        listings = await reader.search(isbn)
        scored: list[dict[str, Any]] = []
        for listing in listings[:8]:
            similarity = title_similarity(book.title, listing.title)
            scored.append(
                {
                    "listing": listing,
                    "similarity": similarity,
                    "verdict": compare(
                        book, ProductListing(title=listing.title, author=listing.author)
                    ),
                }
            )
        attempt.candidates = [
            {
                "asin": entry["listing"].asin,
                "title": entry["listing"].title,
                "author": entry["listing"].author,
                "image": entry["listing"].image_url,
                "url": entry["listing"].product_url,
                "title_similarity": entry["similarity"],
            }
            for entry in scored
        ]
        if not scored:
            return attempt

        scored.sort(key=lambda entry: (entry["similarity"], -entry["listing"].position), reverse=True)
        best = scored[0]
        close = [e for e in scored[1:] if e["similarity"] >= 0.85 and e["similarity"] >= best["similarity"] - 0.05]
        attempt.listing = best["listing"]
        attempt.listing_verdict = best["verdict"]
        if close:
            attempt.ambiguous = True
            attempt.error = (
                f"{len(close) + 1} similarly-titled listings came back for this ISBN "
                "— the right one must be chosen by hand"
            )
        return attempt

    async def _product(self, domain: str, asin: str, via: str, book: InventoryBook) -> Attempt:
        attempt = Attempt(domain=domain, via=via)
        reader = AmazonReader(domain=domain, limiter=self.limiter)
        # Each product-page fetch is its own request and spends budget too.
        self.note_amazon_request()
        attempt.page = await reader.product(asin)
        attempt.page_verdict = compare(book, self._as_listing(attempt.page))
        return attempt

    @staticmethod
    def _as_listing(page) -> ProductListing:
        return ProductListing(
            title=page.title,
            author=page.author,
            publisher=page.publisher,
            year=page.publication_date or page.edition,
            binding=page.binding,
            isbn13=page.isbn13,
            isbn10=page.isbn10,
        )

    async def _locate_via_google(self, domain: str, isbn: str) -> Optional[LocatedProduct]:
        if not settings.amazon_google_assist:
            return None
        try:
            return await locate_on_google(self.limiter, isbn, domain)
        except GoogleUnavailable as exc:
            logger.info("google locator unavailable for %s: %s", isbn, exc)
            return None

    # ------------------------------------------------------------------
    # one row, start to finish
    # ------------------------------------------------------------------
    async def process_row(self, item: dict[str, Any]) -> RowOutcome:
        item = dict(item)
        job_params = item.get("job_params") or {}
        only_missing_amazon = self._effective_only_missing_amazon(item.get("job_params") or {})
        skipped_domains = {str(d).strip().lower() for d in (job_params.get("skipped_domains") or [])}
        code = clean_code(item.get("code"))
        isbn = clean_isbn(item.get("isbn"))
        book = InventoryBook(
            title=item.get("title") or "",
            author=item.get("author") or "",
            publishers=item.get("publishers") or "",
            year=item.get("year") or "",
            binding=item.get("binding") or "",
            isbn=isbn or "",
        )

        # 1. Validating ------------------------------------------------
        await self._stage(item, statuses.VALIDATING, f"Searching for ISBN {isbn or '—'}")
        if not code:
            return await self._fail(item, "CODE is missing — cannot find the inventory record")
        if not isbn:
            return await self._fail(item, "ISBN is missing — nothing to search for")
        domain, link_error = source_domain(item.get("web_link"))
        if link_error:
            return await self._fail(item, link_error)
        multi_source = bool(getattr(self, "_multi_source", False))
        # A row with no WEB LINK is still searched on Amazon by ISBN (Phase 6):
        # `resolve_amazon_target` picks the marketplace named in WEB LINK, or the
        # configured default when the link is empty. A non-marketplace link has
        # already failed above and is never rewritten to Amazon.
        target = resolve_amazon_target(item.get("web_link"), isbn)
        if not target.searchable and not multi_source:
            return await self._fail(
                item, "WEB LINK is empty — no source platform to search for this book"
            )
        if domain and domain in skipped_domains:
            return await self._skip(
                item,
                f"{domain} is paused for this run (its access rules currently block automation), "
                "so this row was left for a later run — nothing was changed",
            )

        book_row, matched_by, note = await self.store.find_book(code, isbn)
        if book_row:
            if (
                only_missing_amazon
                and book_row.get("cover_source") == COVER_SOURCE_TAG
                and book_row.get("cover_image_url")
            ):
                await self._update_item(
                    item["id"],
                    book_id=book_row["id"],
                    book_title=_clip(book_row.get("title"), MAX_TITLE_CHARS),
                    previous_cover_url=book_row.get("cover_image_url"),
                    previous_cover_source=book_row.get("cover_source"),
                    matched_by=matched_by,
                )
                return await self._skip(
                    item,
                    "Cover already comes from the marketplace for this ISBN "
                    "(saved requests by skipping it)",
                )
            await self._update_item(
                item["id"],
                book_id=book_row["id"],
                book_title=_clip(book_row.get("title"), MAX_TITLE_CHARS),
                book_author=_clip(book_row.get("author"), 256),
                book_isbn=book_row.get("isbn13") or book_row.get("isbn"),
                previous_cover_url=book_row.get("cover_image_url"),
                previous_cover_source=book_row.get("cover_source"),
                matched_by=matched_by,
                match_note=_clip(note, 300),
            )
        else:
            return await self._fail(item, note + " — no cover was changed")
        item = {**item, "book_row": book_row}

        # 2. Searching Source ------------------------------------------
        await self._stage(
            item, statuses.SEARCHING, f"Searching {domain} for ISBN {isbn}"
        )
        if mult_source := getattr(self, "_multi_source", False):
            return await self.resolve_sources(item, book, isbn)
        attempt = await self._lookup(domain, isbn, book, reason="")
        if isinstance(attempt, RowOutcome):
            if attempt.status is statuses.NEEDS_REVIEW:
                return await self._review(item, attempt.error or "", stage=attempt.detail)
            return await self._not_found(item, attempt.error or "No matching listing")
        return await self._finish(item, book, attempt, reason="")

    # ------------------------------------------------------------------
    # lookup + decision
    # ------------------------------------------------------------------
    async def _lookup(
        self, domain: str, isbn: str, book: InventoryBook, reason: str
    ) -> "Attempt | RowOutcome":
        """Find the product page on the marketplace named in WEB LINK."""
        cached = await self._cached_search(isbn, domain) if settings.amazon_reuse_search_cache else None
        if cached and cached.get("asin"):
            try:
                attempt = await self._product(domain, cached["asin"], "amazon-search", book)
                attempt.note = "Reused a verified ASIN from an earlier job"
                return attempt
            except SourceBlocked as exc:
                return await self._blocked_outcome(exc, reason)

        search_error = ""
        listing: Optional[Listing] = None
        search_candidates: list[dict[str, Any]] = []
        ambiguous_note = ""
        if self.limiter.is_blocked(domain):
            search_error = self.limiter.blocked_reason(domain)
        else:
            try:
                search = await self._search(domain, isbn, book)
                listing = search.listing
                search_candidates = search.candidates
                if search.ambiguous:
                    ambiguous_note = search.error or "Several listings match this ISBN"
            except SourceBlocked as exc:
                search_error = exc.reason
        if listing:
            try:
                attempt = await self._product(domain, listing.asin, "amazon-search", book)
                attempt.candidates = search_candidates
                similarity = title_similarity(book.title, attempt.page.title)
                if similarity < 0.35 and not attempt.page_verdict.isbn_ok:
                    # A search page for an unknown ISBN still returns "similar
                    # products" — never treat those as a match.
                    return RowOutcome(
                        statuses.NOT_FOUND,
                        error=(
                            "No listing for this ISBN on the source platform "
                            f"(its search returned an unrelated product, title similarity {similarity:.0%})"
                        ),
                    )
                attempt.ambiguous = bool(ambiguous_note)
                attempt.note = ambiguous_note
                return attempt
            except SourceBlocked as exc:
                search_error = exc.reason

        # Amazon's directory did not answer: locate the product page elsewhere.
        located = await self._locate_via_google(domain, isbn)
        if located:
            try:
                attempt = await self._product(domain, located.asin, "amazon-via-google", book)
                attempt.note = (
                    "Product page located through Google Shopping because Amazon's "
                    f"search was unavailable ({snippet(search_error, 160)})"
                )
                return attempt
            except SourceBlocked as exc:
                return await self._blocked_outcome(exc, reason or search_error)

        return RowOutcome(
            statuses.NOT_FOUND,
            error=(
                "No product page could be located for this ISBN on the source platform"
                + (f" ({snippet(search_error, 160)})" if search_error else "")
            ),
        )

    async def _cached_search(self, isbn: str, domain: str) -> Optional[dict[str, Any]]:
        try:
            rows = await self.store.select(
                "amazon_isbn_searches",
                {
                    "select": "asin,verified,status",
                    "isbn": f"eq.{isbn}",
                    "domain": f"eq.{domain}",
                    "verified": "is.true",
                    "limit": "1",
                },
            )
        except StoreError:
            return None
        return rows[0] if rows else None

    async def _blocked_outcome(self, exc: SourceBlocked, reason: str) -> RowOutcome:
        detail = f"{exc.domain} refused automated access: {exc.reason}"
        if reason:
            detail += f" ({snippet(reason, 160)})"
        return RowOutcome(statuses.NEEDS_REVIEW, detail=detail, error=detail)

    # ------------------------------------------------------------------
    # multi-source decision (Amazon first, then Google Books / Open Library)
    # ------------------------------------------------------------------
    async def resolve_sources(self, item: dict, book: InventoryBook, isbn: str) -> RowOutcome:
        """Try the WEB LINK marketplace, then the verified fallbacks.

        Added for the multi-source feature. `process_row` (used by jobs that
        started before this existed) is untouched; jobs started from now on
        call this instead. Amazon keeps its own rules; a fallback can only
        supply a cover after proving the same ISBN through `matching.compare`.
        """
        domain, _ = source_domain(item.get("web_link"))
        # Phase 6: search Amazon by ISBN even without a WEB LINK. The marketplace
        # in WEB LINK always wins; an empty link falls back to the configured
        # default; a non-marketplace link was rejected upstream and never
        # reaches here as an Amazon target.
        target = resolve_amazon_target(item.get("web_link"), isbn)
        domain = target.domain
        amazon_tried = False
        amazon_note = ""
        limiter = getattr(self, "limiter", None)
        blocked = bool(limiter is not None and limiter.is_blocked(domain)) if domain else False
        if not domain:
            amazon_note = (
                "No valid ISBN for an Amazon ISBN search — Google Books only"
                if target.reason == "no-valid-isbn"
                else "Amazon search not attempted for this row"
            )
        elif blocked:
            amazon_note = limiter.blocked_reason(domain)
        elif not self.amazon_budget_available():
            # Per-job Amazon request cap reached: defer without searching.
            return await self._defer(
                item,
                "Amazon request cap for this job reached — the row stays pending "
                "so a resumed run continues it. Not a 'not found'.",
            )
        else:
            amazon_tried = True
            attempt = await self._lookup(domain, isbn, book, reason="")
            if not isinstance(attempt, RowOutcome):
                return await self._finish(item, book, attempt, reason="")
            # Amazon had no usable listing (not found, different edition, blocked):
            # record why and continue with the fallbacks. Its own cover is still
            # the only one that can be written without human review.
            amazon_note = attempt.detail or attempt.error or ""

        if not settings.cover_fallback_enabled:
            if "refused automated access" in amazon_note:
                return await self._review(item, amazon_note)
            return await self._not_found(item, amazon_note or "No matching listing")

        # Search every eligible row. The live cover state decides only whether a
        # marketplace candidate may be offered — never whether the row is looked
        # up. Existing covers stay untouched unless a human approves.
        live_source = (item.get("book_row") or {}).get("cover_source")
        result: LookupResult = await self.resolver.resolve(
            book, isbn, exclude_amazon_cover=is_amazon_cover(live_source)
        )
        tried = result.tried()
        if amazon_tried or amazon_note:
            tried.insert(
                0,
                {
                    "source": provenance.AMAZON,
                    "label": provenance.LABEL[provenance.AMAZON],
                    "state": "checked",
                    "detail": snippet(amazon_note or "no verified listing", 200),
                },
            )
        await self._update_item(item["id"], candidates=_clip(tried, 4000))
        item = {**item, "candidates": _clip(tried, 4000)}

        if result.chosen and result.verdict:
            return await self._apply_fallback(item, book, isbn, result)
        if "refused automated access" in amazon_note and not result.outcomes:
            return await self._review(item, amazon_note)
        summary = result.summary() or "No other source is enabled"

        # D1: a source that was merely *unavailable* (429, quota, 5xx, network)
        # tells us nothing about this ISBN. The row goes back to `Pending` so the
        # resumed run retries it once the service recovers — never `Not Found`.
        if any(o.state == UNAVAILABLE for o in result.outcomes):
            return await self._defer(
                item,
                f"Google Books unavailable for this ISBN — {summary}. "
                "Not a 'not found': the row stays pending and is retried once the "
                "source recovers (its ISBN and candidates are kept).",
            )

        # Only a *successful* search that returned nothing may be Not Found.
        return await self._not_found(
            item, f"{amazon_note or 'No listing at the marketplace'}; fallback — {summary}"
        )

    async def _defer(self, item: dict, message: str) -> RowOutcome:
        """Put a row back in the queue because a source was unavailable.

        The item keeps its ISBN, `candidates` and `history`, so the resumed job
        picks it up with no loss of context. The deferral is bounded: after
        `MAX_DEFERRALS` deferrals the row goes to manual review instead of
        looping forever against a source that never recovers.
        """
        deferrals = sum(
            1
            for h in (item.get("history") or [])
            if isinstance(h, dict) and h.get("reason") == "deferred-unavailable"
        ) + 1
        if deferrals > MAX_DEFERRALS:
            return await self._review(
                item,
                f"{message} (deferred {MAX_DEFERRALS} times already — needs a human)",
                verification="unavailable",
            )
        history = list(item.get("history") or [])
        history.append(
            {
                "at": _now(),
                "status": statuses.PENDING,
                "detail": _clip(message, 500),
                "reason": "deferred-unavailable",   # the deferral counter lives here
            }
        )
        await self._update_item(
            item["id"],
            status=statuses.PENDING,
            stage_detail=_clip("Deferred — source unavailable", 500),
            review_reason=_clip(message, 800),
            error_message=None,
            processed_at=None,
            history=history[-80:],
        )
        return RowOutcome(statuses.PENDING, detail=message)

    async def _apply_fallback(
        self, item: dict, book: InventoryBook, isbn: str, result: LookupResult
    ) -> RowOutcome:
        """Verified fallback → same download/validate/upload/update path."""
        candidate = result.chosen
        verdict = result.verdict
        source = candidate.source
        assert candidate is not None and verdict is not None

        # Traceability: the volume/edition id, the URL and the volumes considered
        # are stored on the item, so every candidate can be traced after the run.
        # The strict gate is always re-run against THIS row's metadata: a result
        # computed for another row (or by an older code path) is never trusted.
        strict = strict_verify(book, strict_listing(candidate))
        # Record the tier so every stored candidate is auditable: which tier it
        # reached and why. `checks` already carries the publisher relationship
        # kind and the rule that fired.
        audit_checks = {
            **strict.checks,
            "tier": f"{strict.tier} ({strict.tier_reason})",
        }
        await self._update_item(
            item["id"],
            product_title=_clip(candidate.title, MAX_TITLE_CHARS),
            product_author=_clip(candidate.author, 256),
            product_publisher=_clip(candidate.publisher, 256),
            product_year=_clip(candidate.year, 64),
            product_binding=_clip(candidate.binding, 64),
            product_isbn=candidate.product_isbn,
            product_asin=candidate.record_id or None,
            product_url=candidate.product_url or None,
            match_via=candidate.via,
            candidates=_clip(result.considered_volumes(), 4000),
            strict_checks=_clip(audit_checks, 2000),
            verification=self._verification_text(verdict, strict, source),
            review_reason=_clip(
                "; ".join(dict.fromkeys(list(verdict.reasons) + list(strict.reasons))), 800
            ),
            attempts=(item.get("attempts") or 0) + 1,
        )
        item = {**item, "verdict": verdict, "strict": strict}
        item["candidates"] = _clip(result.considered_volumes(), 4000)

        if not self._may_auto_apply(item, strict):
            return await self._review(
                item,
                "; ".join(strict.reasons)
                or "; ".join(verdict.reasons)
                or f"{provenance.LABEL[source]} matched the ISBN but needs confirmation",
                verification=verdict.level,
                approved_available=verdict.isbn_ok,
            )

        await self._stage(item, statuses.MATCH_FOUND, snippet(candidate.title, 120))
        await self._stage(
            item,
            statuses.ISBN_VERIFIED,
            f"ISBN {candidate.product_isbn} verified on {provenance.LABEL[source]}",
        )
        page = SimpleNamespace(
            image_candidates=candidate.image_candidates,
            isbn13=candidate.product_isbn,
            isbn10=isbn if len(isbn) == 10 else isbn10_from_isbn13(isbn),
            asin=candidate.record_id or None,
            title=candidate.title,
            url=candidate.product_url,
        )
        return await self.fetch_and_apply(
            item,
            page,
            cover_source=_cover_source_for(source),
            key_suffix=source,
            strict=strict,
        )

    @staticmethod
    def _verification_text(verdict, strict: StrictResult, source: str) -> str:
        base = f"{verdict.level} · {provenance.LABEL.get(source, source)}"
        return base if strict.verified else f"{base} · strict failed"

    def _may_auto_apply(self, item: dict, strict: StrictResult) -> bool:
        """Only a strict pass, on a non-Amazon cover, may be written without a human."""
        verdict = item.get("verdict")
        if verdict is None or not verdict.isbn_ok:
            return False
        if not strict.verified:
            return False
        return not is_amazon_cover((item.get("book_row") or {}).get("cover_source"))

    # ------------------------------------------------------------------
    # decision → image → upload → database
    # ------------------------------------------------------------------
    async def _finish(
        self, item: dict, book: InventoryBook, attempt: Attempt, reason: str
    ) -> RowOutcome:
        page = attempt.page
        verdict = attempt.page_verdict
        product = self._as_listing(page)
        if page.edition:
            verdict.checks["edition"] = page.edition
        await self._update_item(
            item["id"],
            product_title=_clip(page.title, MAX_TITLE_CHARS),
            product_author=_clip(page.author, 256),
            product_publisher=_clip(page.publisher, 256),
            product_year=_clip(page.publication_date or page.edition, 64),
            product_binding=_clip(page.binding, 64),
            product_isbn=page.isbn13 or page.isbn10,
            product_asin=page.asin,
            product_url=page.url,
            match_via=attempt.via,
            candidates=_clip(attempt.candidates, 4000),
            verification=f"{verdict.level} · title {title_similarity(book.title, product.title):.0%}",
            review_reason=_clip("; ".join(verdict.reasons), 800),
            attempts=(item.get("attempts") or 0) + 1,
        )
        item = {**item, "verdict": verdict, "page": page, "attempt": attempt}

        await self._store_search(attempt, verdict, item)

        if attempt.ambiguous:
            return await self._review(
                item, attempt.note or "Several listings match this ISBN",
                verification=verdict.level, approved_available=False,
            )
        if verdict.level == TITLE_ONLY:
            return await self._review(
                item,
                "ISBN could not be verified from the source listing — the title matches, "
                "but nothing confirms it is the same book",
                verification=verdict.level,
            )
        if not verdict.isbn_ok:
            return await self._review(
                item,
                "; ".join(verdict.reasons) or "Source listing does not match this ISBN",
                verification=verdict.level,
            )
        if verdict.reasons:
            return await self._review(
                item,
                "; ".join(verdict.reasons),
                verification=verdict.level,
                approved_available=True,
            )
        if attempt.via == "amazon-via-google" and not settings.amazon_allow_google_assisted:
            return await self._review(
                item,
                "Product page located through Google Shopping because the marketplace's own "
                "search was unavailable — confirm before replacing the cover",
                verification=verdict.level,
                approved_available=True,
            )

        await self._stage(item, statuses.MATCH_FOUND, snippet(page.title, 120))
        await self._stage(
            item,
            statuses.ISBN_VERIFIED,
            f"ISBN {page.isbn13 or page.isbn10} verified on {attempt.domain}",
        )
        return await self.fetch_and_apply(item, page)

    async def _store_search(self, attempt: Attempt, verdict, item: dict) -> None:
        """Remember the verified ISBN -> ASIN mapping for later jobs."""
        page = attempt.page
        isbn = clean_isbn(item.get("isbn"))
        if not page or not verdict.isbn_ok or not isbn:
            return
        try:
            await self.store.upsert(
                "amazon_isbn_searches",
                [
                    {
                        "isbn": isbn,
                        "domain": attempt.domain,
                        "status": "ok",
                        "asin": page.asin,
                        "product_title": _clip(page.title, MAX_TITLE_CHARS),
                        "product_author": _clip(page.author, 256),
                        "product_publisher": _clip(page.publisher, 256),
                        "product_year": _clip(page.publication_date or page.edition, 64),
                        "product_binding": _clip(page.binding, 64),
                        "product_isbn": page.isbn13 or page.isbn10,
                        "product_url": page.url,
                        "product_image_url": (page.image_candidates[0] if page.image_candidates else None),
                        "match_via": attempt.via,
                        "candidates": _clip(attempt.candidates, 4000),
                        "verified": True,
                        "job_id": item.get("job_id"),
                        "updated_at": _now(),
                    }
                ],
                on_conflict="isbn,domain",
            )
        except StoreError as exc:  # the cache is best-effort
            logger.info("search cache write skipped: %s", exc)


    async def fetch_and_apply(
        self,
        item: dict,
        page,
        *,
        cover_source: str = COVER_SOURCE_TAG,
        key_suffix: str = "",
        strict: Optional[StrictResult] = None,
        approved: bool = False,
    ) -> RowOutcome:
        """Download → validate → upload → verify upload → update the book row.

        Nothing is written to `books` unless all of these hold at write time:

        * the strict six-field gate passed (or an admin explicitly approved);
        * the live `books` row still carries the cover that was shown, and it is
          not a marketplace (`amazon-isbn`) cover — those are never replaced by
          a fallback, whatever the job state says;
        * the conditional UPDATE actually matched a row.

        `cover_source` is the value written to `books.cover_source`
        (`amazon-isbn`, `google-books`, `open-library`, `manual`); `key_suffix`
        keeps fallback uploads in their own storage object, so an Amazon file is
        never overwritten by another source.
        """
        image_url = next((u for u in page.image_candidates if u), "")
        verdict = item.get("verdict")
        if not image_url:
            return await self._review(
                item,
                "The product page carries no cover image",
                verification=verdict.level if verdict else None,
            )
        await self._update_item(item["id"], product_image_url=image_url[:1000])

        try:
            data = await self.limiter.get_bytes(image_url)
        except Exception as exc:  # noqa: BLE001 — every download failure is retryable
            return await self._fail(
                item, f"Cover download failed: {snippet(str(exc), 200)}", stage="download"
            )
        try:
            cover: CoverImage = validate_cover(data, image_url)
        except ImageRejected as exc:
            return await self._review(
                item, f"The downloaded image was rejected: {exc}", stage="image rejected"
            )
        await self._stage(
            item,
            statuses.IMAGE_DOWNLOADED,
            f"{cover.width}x{cover.height}px · {cover.content_type} · {cover.bytes // 1024} KB",
            image_width=cover.width,
            image_height=cover.height,
            image_bytes=cover.bytes,
            image_content_type=cover.content_type,
            temperature=cover.temperature,
        )

        code = clean_code(item.get("code")) or "unknown"
        isbn13 = page.isbn13 or clean_isbn(item.get("isbn")) or page.isbn10 or "noisbn"
        upload_key = f"{_safe_key(code)}_{_safe_key(isbn13)}"
        if key_suffix:
            upload_key = f"{upload_key}_{_safe_key(key_suffix)}"

        # ---- the write gate: prove it is still safe to touch this book ----
        book_id = (item.get("book_row") or {}).get("id") or item.get("book_id")
        if not book_id:
            return await self._fail(
                item, "The inventory row disappeared before the update", stage="database"
            )

        if strict is not None and not strict.verified and not approved:
            return await self._review(
                item,
                "Strict verification did not pass: " + "; ".join(strict.reasons),
                verification=verdict.level if verdict else None,
            )

        try:
            live = await self.store.get_live_cover(book_id)
        except StoreError as exc:
            return await self._fail(
                item,
                f"The book could not be re-read before the update: {snippet(str(exc), 160)}",
                stage="database",
            )
        if live is None:
            return await self._fail(
                item, "The inventory row disappeared before the update", stage="database"
            )

        # `expected` is the cover the live row carries right now. The conditional
        # UPDATE uses it, so a change that lands *between* this read and the write
        # still cannot be overwritten (the WHERE clause will not match).
        expected = live.get("cover_image_url")

        # Independent guard: a marketplace cover is final. It reads the live row
        # every time and does not rely on job status, the eligibility CSV or on
        # `only_missing_amazon`.
        if is_amazon_cover(live.get("cover_source")) and cover_source != COVER_SOURCE_TAG:
            return await self._skip(
                item,
                "The live book already carries a marketplace (Amazon) cover — "
                "this fallback candidate was not applied",
            )

        if not approved:
            # The comparison the admin saw must still be the current state: a
            # cover that changed meanwhile is never overwritten.
            shown = (item.get("previous_cover_url") or "").strip()
            if (expected or "").strip() != shown:
                return await self._review(
                    item,
                    "The book's cover changed after this comparison was displayed — "
                    "nothing was written; review it again",
                    verification=verdict.level if verdict else None,
                )

        client = self.store.http_client()
        try:
            await ensure_bucket(client)
            url = await upload_cover_object(
                client, upload_key, CoverHit(cover.data, cover.content_type, cover_source)
            )
        except Exception as exc:  # noqa: BLE001
            return await self._fail(
                item, f"Cover upload failed: {snippet(str(exc), 200)}", stage="upload"
            )
        if not url:
            return await self._fail(
                item, "Cover upload failed (storage rejected the file)", stage="upload"
            )
        if not await storage_object_exists(client, url):
            return await self._fail(
                item,
                "The uploaded cover could not be read back from storage, so the book "
                "was left unchanged",
                stage="upload",
            )
        await self._stage(item, statuses.IMAGE_UPLOADED, url, new_cover_url=url, upload_key=upload_key)

        try:
            ok = await self.store.update_cover_if_unchanged(
                book_id, url=url, source=cover_source, expected_cover_url=expected
            )
        except StoreError as exc:
            logger.warning("cover update failed for book %s: %s", book_id, exc)
            ok = False
        if not ok:
            return await self._fail(
                item,
                "The database update did not apply — the existing cover was kept",
                stage="database",
            )
        await self._stage(item, statuses.DB_UPDATED, f"cover_image_url set for {item.get('code')}")
        return RowOutcome(statuses.DB_UPDATED, detail="Cover updated")


    # ------------------------------------------------------------------
    # terminal helpers
    # ------------------------------------------------------------------
    async def _review(
        self,
        item: dict,
        reason: str,
        *,
        stage: str = "",
        verification: Optional[str] = None,
        approved_available: bool = True,
    ) -> RowOutcome:
        patch: dict[str, Any] = {
            "status": statuses.NEEDS_REVIEW,
            "review_reason": _clip(reason, 800),
            "stage_detail": _clip(stage or reason, 500),
            "processed_at": _now(),
        }
        if verification:
            patch["verification"] = verification
        if not approved_available:
            patch["error_message"] = _clip(reason, 800)
        history = list(item.get("history") or [])
        history.append({"at": _now(), "status": statuses.NEEDS_REVIEW, "detail": _clip(reason, 500)})
        patch["history"] = history[-80:]
        await self._update_item(item["id"], **patch)
        return RowOutcome(statuses.NEEDS_REVIEW, detail=reason)

    async def _not_found(self, item: dict, message: str) -> RowOutcome:
        await self._stage(item, statuses.NOT_FOUND, message, processed_at=_now(), error_message=_clip(message, 800))
        return RowOutcome(statuses.NOT_FOUND, error=message)

    async def _skip(self, item: dict, message: str) -> RowOutcome:
        await self._stage(
            item,
            statuses.SKIPPED,
            message,
            processed_at=_now(),
        )
        return RowOutcome(statuses.SKIPPED, detail=message)

    async def _fail(self, item: dict, message: str, *, stage: str = "") -> RowOutcome:
        await self._stage(
            item,
            statuses.FAILED,
            stage or message,
            processed_at=_now(),
            error_message=_clip(message, 800),
        )
        return RowOutcome(statuses.FAILED, error=message)
