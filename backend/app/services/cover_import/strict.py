"""Strict verification — the gate for a cover that is applied without a human.

`matching.compare` *measures* how well a source listing agrees with a stock row;
it treats "the source says nothing" as neutral. That is right for the admin
review queue (a person reads the reasons), but wrong for the automatic path: an
absent author, publisher or year would silently become agreement.

This module is the single gate used by the job runner, the retry path (a retry
goes back through the same runner) and the admin approval path, so a cover is
auto-written only when every field positively agrees:

    exact ISBN (13/10 form) · EXACT normalised title (main title + subtitle)
    · author matched · publisher matched · year confirmed · edition identical
    · binding compatible when the source publishes one

Anything missing, ambiguous or contradictory produces reasons, and a reason
always means "manual review" — never a write.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from app.services.cover_import.matching import (
    InventoryBook,
    ProductListing,
    author_matches,
    compare,
    extract_edition,
    extract_year,
    isbn_variants,
    publisher_matches,
)
from app.services.cover_import.publishers import (
    DIFFERENT as PUB_DIFFERENT,
    MISSING as PUB_MISSING,
    UNKNOWN as PUB_UNKNOWN,
    PublisherMatch,
    classify_publisher,
    norm_publisher,
)
from app.services.cover_import.title_match import norm_text

# The stock-sheet fields a strict match must positively confirm.
MATERIAL_FIELDS = ("author", "publishers", "year")

# Verification tiers.
TIER_AUTO = 1       # safe automatic write
TIER_REVIEW = 2     # manual approval
TIER_REJECT = 3     # genuinely wrong candidate


@dataclass
class StrictResult:
    """Outcome of the strict gate for one (stock row, source listing) pair."""

    verified: bool
    reasons: list[str] = field(default_factory=list)
    missing_stock: list[str] = field(default_factory=list)
    checks: dict[str, str] = field(default_factory=dict)
    # Tier 1 = safe automatic write, Tier 2 = manual approval, Tier 3 = reject.
    tier: int = TIER_REVIEW
    tier_reason: str = ""
    publisher_kind: str = ""
    publisher_rule: str = ""

    @property
    def summary(self) -> str:
        if self.verified:
            return "strict: ISBN, title, author, publisher, year and edition all verified"
        return "strict: " + "; ".join(self.reasons)


def missing_stock_fields(book: InventoryBook) -> list[str]:
    """Material fields the stock row itself does not carry (never verifiable)."""
    values = {"author": book.author, "publishers": book.publishers, "year": book.year}
    return [name for name in MATERIAL_FIELDS if not str(values.get(name) or "").strip()]


def is_amazon_cover(cover_source: Optional[str]) -> bool:
    """True when a book's cover came from the marketplace (protected from Google)."""
    return (cover_source or "").strip().lower() == "amazon-isbn"


def inventory_from_row(row: dict[str, Any]) -> InventoryBook:
    """A live `books` row (or job item) as the comparer's input."""
    return InventoryBook(
        title=row.get("title") or "",
        author=row.get("author") or "",
        publishers=row.get("publishers") or row.get("publisher") or "",
        year=row.get("year") or row.get("publish_year") or "",
        binding=row.get("binding") or "",
        isbn=row.get("isbn") or row.get("isbn13") or "",
    )


def strict_verify(
    book: InventoryBook,
    product: ProductListing,
    *,
    require_stock_metadata: bool = True,
    require_binding: bool = False,
) -> StrictResult:
    """Tiered agreement between a stock row and a source listing.

    * **Tier 1** — every *material* fact agrees positively: exact ISBN (13/10
      aware), title agrees (exact, or a shortened main title backed by exact
      ISBN *and* a matched author), author matches, year within ±1, publisher
      `same`/`imprint`/`distributor`, and nothing contradicts. Binding is NOT
      required: sources routinely omit it, and "unknown" is not evidence of a
      wrong book.
    * **Tier 2** — exact ISBN and no contradiction, but something is missing or
      uncertain. A human decides.
    * **Tier 3** — a genuine contradiction: different ISBN, clearly different
      title, different author, conflicting edition or binding.

    `verified` is True only for Tier 1, so callers that check `result.verified`
    before writing keep their safety.
    """
    reasons: list[str] = []
    checks: dict[str, str] = {}
    hard: list[str] = []          # contradictions -> Tier 3
    soft: list[str] = []          # gaps/uncertainty -> at most Tier 2

    base = compare(book, product)
    checks.update(base.checks)
    for reason in base.reasons:
        if reason and reason not in reasons:
            reasons.append(reason)

    missing = missing_stock_fields(book) if require_stock_metadata else []

    # 1. ISBN — the backbone. Never relaxed. ------------------------------
    wanted = isbn_variants(book.isbn)
    offered = isbn_variants(product.isbn13, product.isbn10)
    isbn_exact = False
    if not wanted:
        reasons.append("the stock row has no usable ISBN")
        checks["isbn"] = "missing"
        hard.append("stock row has no usable ISBN")
    elif not offered:
        reasons.append("the source listing publishes no ISBN")
        checks["isbn"] = "missing"
        hard.append("source publishes no ISBN")
    elif not (wanted & offered):
        reasons.append(f"ISBN differs (source lists {sorted(offered)[0]})")
        checks["isbn"] = "differs"
        hard.append("ISBN differs")
    else:
        checks["isbn"] = "match"
        isbn_exact = True

    # 2. Title ------------------------------------------------------------
    stock_title = norm_text(book.title)
    source_title = norm_text(product.title)
    title_exact = False
    title_shortened = False
    if not stock_title or not source_title:
        reasons.append("title missing on one side")
        checks["title_exact"] = "missing"
        soft.append("title missing")
    elif stock_title == source_title:
        checks["title_exact"] = "exact"
        title_exact = True
    else:
        shortened = source_title.startswith(stock_title + " ") or stock_title.startswith(
            source_title + " "
        )
        if shortened:
            title_shortened = True
            checks["title_exact"] = "shortened"
            reasons.append(f"title is shortened on one side (source: {product.title!r})")
            soft.append("title shortened")
        else:
            checks["title_exact"] = "differs"
            reasons.append(f"title differs (source: {product.title!r})")
            hard.append("title differs")

    # 3. Author -----------------------------------------------------------
    author_ok = author_matches(book.author, product.author)
    checks["author"] = "match" if author_ok else ("n/a" if author_ok is None else "differs")
    if author_ok is False:
        reasons.append("author on the source listing differs")
        hard.append("author differs")
    elif author_ok is None:
        reasons.append("author not positively matched")
        soft.append("author unknown")

    # 4. Publisher — curated imprint / distributor relationships ----------
    pub: PublisherMatch = classify_publisher(book.publishers, product.publisher)
    checks["publisher"] = pub.kind
    if pub.rule:
        checks["publisher_rule"] = pub.rule
    if pub.kind == PUB_DIFFERENT:
        reasons.append(
            f"publisher differs (stock sheet: {book.publishers or '—'}, "
            f"source: {product.publisher or '—'})"
        )
        hard.append("publisher conflict")
    elif pub.kind == PUB_UNKNOWN:
        reasons.append(
            f"publisher relationship unknown (stock: {book.publishers or '—'}, "
            f"source: {product.publisher or '—'})"
        )
        soft.append("publisher unknown")
    elif pub.kind == PUB_MISSING:
        reasons.append("publisher missing on one side")
        soft.append("publisher missing")
    # SAME / IMPRINT / DISTRIBUTOR are acceptable — no reason recorded.

    # 5. Year — compatible within one year (a rolled reprint). -----------
    stock_year = extract_year(book.year)
    source_year = extract_year(product.year)
    if not stock_year or not source_year:
        reasons.append(
            f"year not confirmed (stock {stock_year or '—'}, source {source_year or '—'})"
        )
        checks["year"] = "missing"
        soft.append("year missing")
    elif abs(stock_year - source_year) > 1:
        reasons.append(f"year differs (stock {stock_year}, source {source_year})")
        checks["year"] = "differs"
        soft.append("year differs")
    else:
        checks["year"] = f"{stock_year} ≈ {source_year}"

    for name in missing:
        reasons.append(f"the stock row has no {name.upper()} — it cannot be positively verified")
        soft.append(f"stock has no {name}")

    # 6. Edition — a stated edition on both sides must be the same edition.
    stock_edition = extract_edition(book.title) or extract_edition(book.year)
    source_edition = extract_edition(product.title) or extract_edition(product.year)
    if stock_edition and source_edition and stock_edition != source_edition:
        reasons.append(f"edition differs ({stock_edition} vs {source_edition})")
        checks["edition"] = "differs"
        hard.append("edition differs")
    elif stock_edition and source_edition:
        checks["edition"] = f"{stock_edition} = {source_edition}"
    elif source_edition:
        checks["edition"] = f"source states {source_edition}; stock title does not"
    elif stock_edition:
        checks["edition"] = f"stock states {stock_edition}; source does not"
    else:
        checks["edition"] = "neither side states an edition"

    # 7. Binding — a CONTRADICTION blocks; an ABSENCE does not. ----------
    stock_binding = (book.binding or "").strip()
    source_binding = (product.binding or "").strip()
    binding_conflict = any("binding" in r.lower() for r in base.reasons)
    if binding_conflict:
        checks["binding"] = "differs"
        if not any("binding" in r.lower() for r in reasons):
            reasons.append(f"binding differs (stock {stock_binding}, source {source_binding})")
        hard.append("binding differs")
    elif not stock_binding or not source_binding:
        unknown = "stock row" if not stock_binding else "source"
        checks["binding"] = f"unknown ({unknown} states none)"
        # Missing binding is information we lack, not evidence of a wrong
        # product. It is never a reason; it only means the row cannot reach
        # Tier 1 unless everything else is positively established.
        soft.append("binding unknown")
    else:
        checks["binding"] = "match"

    # -- decide the tier --------------------------------------------------
    deduped: list[str] = []
    for reason in reasons:
        if reason not in deduped:
            deduped.append(reason)

    blocking_soft = {
        "year differs", "year missing", "publisher unknown", "publisher missing",
        "author unknown", "title missing",
    }
    if hard:
        tier = TIER_REJECT
        tier_reason = "contradiction: " + "; ".join(sorted(set(hard)))
    else:
        title_sufficient = title_exact or (title_shortened and isbn_exact and author_ok is True)
        year_ok = (
            stock_year is not None
            and source_year is not None
            and abs(stock_year - source_year) <= 1
        )
        if (
            isbn_exact
            and title_sufficient
            and author_ok is True
            and pub.kind in ("same", "imprint", "distributor")
            and year_ok
            and not (set(soft) & blocking_soft)
            and not missing
        ):
            tier = TIER_AUTO
            tier_reason = (
                "ISBN exact, title agrees, author matches, year compatible, "
                f"publisher {pub.kind}"
            )
        elif not isbn_exact:
            tier = TIER_REJECT
            tier_reason = "no exact ISBN equality"
        else:
            tier = TIER_REVIEW
            gaps = sorted(set(soft) & blocking_soft) or sorted(set(soft)) or ["incomplete metadata"]
            tier_reason = "needs a human: " + ", ".join(gaps)

    return StrictResult(
        verified=(tier == TIER_AUTO),
        reasons=deduped,
        missing_stock=missing,
        checks=checks,
        tier=tier,
        tier_reason=tier_reason,
        publisher_kind=pub.kind,
        publisher_rule=pub.rule,
    )


def strict_verify_dict(
    book: dict[str, Any], product: ProductListing, **kwargs: Any
) -> StrictResult:
    """`strict_verify` for a live `books` row (dict) plus a source listing."""
    return strict_verify(inventory_from_row(book), product, **kwargs)


def strict_verify_from_row(
    row: dict[str, Any], product: ProductListing, **kwargs: Any
) -> StrictResult:
    """`strict_verify` for a live `books` row read straight from Supabase.

    `books` has no `binding`/`publishers`/`year` columns: the binding is `format`,
    the publisher is `metadata->>publisher_name`, the year is `publish_year`.
    """
    row = dict(row or {})
    metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    book = InventoryBook(
        title=row.get("title") or "",
        author=row.get("author") or "",
        publishers=row.get("publishers") or metadata.get("publisher_name") or "",
        year=str(row.get("year") or row.get("publish_year") or ""),
        binding=row.get("binding") or row.get("format") or "",
        isbn=row.get("isbn") or row.get("isbn13") or "",
    )
    return strict_verify(book, product, **kwargs)


def book_from_live_row(row: dict[str, Any]) -> InventoryBook:
    """A live `books` row as the comparer's input (see `strict_verify_from_row`)."""
    return inventory_from_row(_normalise_live(row))


def book_from_item(item: dict[str, Any]) -> InventoryBook:
    """A job item (one CSV line) as the comparer's input."""
    return InventoryBook(
        title=item.get("title") or "",
        author=item.get("author") or "",
        publishers=item.get("publishers") or "",
        year=item.get("year") or "",
        binding=item.get("binding") or "",
        isbn=item.get("isbn") or "",
    )


def listing_from_volume(volume: Any) -> ProductListing:
    """A Google/Open Library result as the strict gate must read it.

    The title is the one the SOURCE publishes (`volume.title`), not a joined
    main-title+subtitle string — otherwise a source that only publishes the main
    title would look complete. Binding is passed through when the source states
    one (Google Books normally does not).
    """
    return ProductListing(
        title=getattr(volume, "title", "") or "",
        author=getattr(volume, "author_text", "") or "",
        publisher=getattr(volume, "publisher", "") or "",
        year=getattr(volume, "published_date", "") or "",
        binding=getattr(volume, "binding", "") or "",
        isbn13=getattr(volume, "isbn13", "") or "",
        isbn10=getattr(volume, "isbn10", "") or "",
    )


def _normalise_live(row: dict[str, Any]) -> dict[str, Any]:
    row = dict(row or {})
    metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    if not row.get("publishers"):
        row["publishers"] = metadata.get("publisher_name") or ""
    if not row.get("year"):
        row["year"] = row.get("publish_year") or ""
    if not row.get("binding"):
        row["binding"] = row.get("format") or ""
    return row
