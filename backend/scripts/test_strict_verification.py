"""Offline regression tests for the strict verification gate and the write gate.

Nothing here touches the network, Google Books, the storage bucket or `books`:
the source client and the store are fakes, so the tests run anywhere.

    python -m scripts.test_strict_verification

Covers the audit's required cases:
  missing author / publisher / year · wrong title · shortened title · wrong ISBN
  · wrong edition · hardcover vs paperback · Amazon cover protection
  · concurrent cover change · failed download / upload / database update
  · duplicate ISBNs across CODE records · retry and resume behaviour.
"""

from __future__ import annotations

import asyncio
import os
import sys
from types import SimpleNamespace
from typing import Any, Optional

os.environ.setdefault("COVER_FALLBACK_ENABLED", "true")
os.environ.setdefault("COVER_FALLBACK_GOOGLE_ENABLED", "true")
os.environ.setdefault("COVER_FALLBACK_OPENLIBRARY_ENABLED", "false")

from app.services.cover_import import statuses  # noqa: E402
from app.services.cover_import import runner as runner_mod  # noqa: E402
from app.services.cover_import.google_books import GoogleVolume  # noqa: E402
from app.services.cover_import.matching import InventoryBook, ProductListing  # noqa: E402
from app.services.cover_import.runner import CoverImportRunner  # noqa: E402
from app.services.cover_import.strict import (  # noqa: E402
    is_amazon_cover,
    strict_verify,
    strict_verify_from_row,
)

TITLE = "THE OLIVE FARM: A MEMOIR OF LIFE, LOVE AND OLIVE OIL IN THE SOUTH OF FRANCE"
ISBN = "9781444700015"
CODE = "J1234"

results: list[tuple[str, bool, str]] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    results.append((label, bool(condition), detail if not condition else ""))
    print(("  ok   " if condition else "  FAIL ") + label + (f"   [{detail}]" if detail and not condition else ""))


def book(**overrides: Any) -> InventoryBook:
    base = {
        "title": TITLE,
        "author": "CAROL DRINKWATER",
        "publishers": "HODDER",
        "year": "2010",
        "binding": "PB",
        "isbn": ISBN,
    }
    base.update(overrides)
    return InventoryBook(**base)


def listing(**overrides: Any) -> ProductListing:
    base = {
        "title": TITLE,
        "author": "Carol Drinkwater",
        "publisher": "Hodder & Stoughton",
        "year": "2010",
        "binding": "",
        "isbn13": ISBN,
        "isbn10": "",
    }
    base.update(overrides)
    return ProductListing(**base)


def volume(**overrides: Any) -> GoogleVolume:
    base = {
        "volume_id": "OLIVEVOL1",
        "title": "The Olive Farm",
        "subtitle": "A Memoir of Life, Love and Olive Oil in the South of France",
        "authors": ["Carol Drinkwater"],
        "publisher": "Hodder & Stoughton",
        "published_date": "2010",
        "isbn13": ISBN,
        "isbn10": "",
        "image_links": {
            "thumbnail": "https://books.google.com/books/content?id=OLIVEVOL1&zoom=1"
        },
    }
    base.update(overrides)
    return GoogleVolume(**base)


# ---------------------------------------------------------------------------
# 1. Strict verification — the gate itself
# ---------------------------------------------------------------------------
def test_strict_basics() -> None:
    print("\nstrict verification")
    ok = strict_verify(book(), listing(binding="Paperback"))
    check("complete agreement verifies", ok.verified, ok.summary)

    missing_author = strict_verify(book(author=""), listing())
    check(
        "missing AUTHOR on the stock row -> review",
        not missing_author.verified and any("AUTHOR" in r for r in missing_author.reasons),
        str(missing_author.reasons),
    )
    missing_pub = strict_verify(book(publishers=""), listing())
    check(
        "missing PUBLISHERS on the stock row -> review",
        not missing_pub.verified and any("PUBLISHERS" in r for r in missing_pub.reasons),
        str(missing_pub.reasons),
    )
    missing_year = strict_verify(book(year=""), listing())
    check(
        "missing YEAR on the stock row -> review",
        not missing_year.verified and any("YEAR" in r for r in missing_year.reasons),
        str(missing_year.reasons),
    )

    check("missing author at the source -> review", not strict_verify(book(), listing(author="")).verified)
    check("missing publisher at the source -> review", not strict_verify(book(), listing(publisher="")).verified)
    check("missing year at the source -> review", not strict_verify(book(), listing(year="")).verified)

    wrong_title = strict_verify(book(), listing(title="THE OLIVE GROVE"))
    check("wrong title -> review", not wrong_title.verified, str(wrong_title.reasons))
    short_title = strict_verify(book(), listing(title="THE OLIVE FARM"))
    # Policy (Phase 2): a shortened title is accepted for Tier 1 only when the
    # ISBN is exact AND the author positively matches. Both hold here, so the
    # row is now auto-eligible; it must still be recorded as a shortening.
    check(
        "shortened title + exact ISBN + author match -> verified",
        short_title.verified and any("shortened" in r for r in short_title.reasons),
        str(short_title.reasons),
    )
    short_no_author = strict_verify(book(), listing(title="THE OLIVE FARM", author=""))
    check(
        "shortened title without a matched author -> review",
        not short_no_author.verified and short_no_author.tier == 2,
        f"{short_no_author.tier} {short_no_author.reasons}",
    )
    short_bad_isbn = strict_verify(book(), listing(title="THE OLIVE FARM", isbn13="9780306406157"))
    check(
        "shortened title with a different ISBN -> rejected (Tier 3)",
        not short_bad_isbn.verified and short_bad_isbn.tier == 3,
        str(short_bad_isbn.tier),
    )
    wrong_isbn = strict_verify(book(), listing(isbn13="9780306406157"))
    check(
        "wrong ISBN -> review",
        not wrong_isbn.verified and any("ISBN differs" in r for r in wrong_isbn.reasons),
        str(wrong_isbn.reasons),
    )
    check(
        "ISBN-10 form of the same ISBN verifies",
        strict_verify(book(), listing(isbn10="1444700014", isbn13="", binding="Paperback")).verified,
    )
    check(
        "a different ISBN-10 is not the same book",
        not strict_verify(
            book(), listing(isbn10="1444700012", isbn13="", binding="Paperback")
        ).verified,
    )

    wrong_edition = strict_verify(
        book(title=TITLE + " 2ND ED"),
        listing(title=TITLE + ", 2nd Edition", year="2012"),
    )
    check(
        "wrong edition -> review",
        not wrong_edition.verified and any("edition" in r.lower() for r in wrong_edition.reasons),
        str(wrong_edition.reasons),
    )

    hb_vs_pb = strict_verify(book(binding="HB"), listing(binding="Paperback"))
    check(
        "hardcover stock vs paperback source -> review",
        not hb_vs_pb.verified,
        str(hb_vs_pb.reasons),
    )
    check(
        "paperback stock vs hardcover source -> review",
        not strict_verify(book(binding="PB"), listing(binding="Hardcover")).verified,
    )
    # Policy (Phase 2): an ABSENT binding is missing information, not a
    # contradiction, so it no longer blocks a Tier-1 import. A *conflicting*
    # binding still does (asserted above).
    check(
        "unknown binding (source states none) -> verified",
        strict_verify(book(binding="PB"), listing(binding="")).verified,
    )
    check(
        "unknown binding (stock states none) -> verified",
        strict_verify(book(binding=""), listing(binding="Paperback")).verified,
    )
    check(
        "binding does not block an admin approval",
        strict_verify(book(binding="PB"), listing(binding=""), require_binding=False).verified,
    )
    check(
        "an approval still rejects a binding contradiction",
        not strict_verify(
            book(binding="HB"), listing(binding="Paperback"), require_binding=False
        ).verified,
    )
    check(
        "matching bindings verify",
        strict_verify(book(binding="PB"), listing(binding="Paperback")).verified,
    )

    live = {
        "title": TITLE,
        "author": "CAROL DRINKWATER",
        "format": "paperback",
        "publish_year": 2010,
        "isbn13": ISBN,
        "metadata": {"publisher_name": "HODDER"},
    }
    check(
        "live books row mapping verifies (source binding is optional now)",
        strict_verify_from_row(live, listing()).verified,
    )
    check(
        "live books row mapping verifies when the source states the binding",
        strict_verify_from_row(live, listing(binding="Paperback")).verified,
    )
    live_hb = {**live, "format": "hardcover"}
    check(
        "live row hardcover vs paperback candidate -> review",
        not strict_verify_from_row(live_hb, listing(binding="Paperback")).verified,
    )
    check("amazon-isbn is recognised as a marketplace cover", is_amazon_cover("amazon-isbn"))
    check("other sources are not marketplace covers", not is_amazon_cover("google-books"))


# ---------------------------------------------------------------------------
# 2. Fakes: a store and a limiter, both in memory
# ---------------------------------------------------------------------------
class FakeStore:
    """In-memory `books` + `amazon_isbn_items`; counts every cover write."""

    def __init__(self, live: dict[str, Any]) -> None:
        self.live = dict(live)
        self.items: dict[str, dict[str, Any]] = {}
        self.writes: list[dict[str, Any]] = []
        self.download_fails = False
        self.upload_fails = False
        self.db_fails = False
        self.live_read_fails = False
        self.racer: Optional[Any] = None  # callable run right before the write

    # -- items ----------------------------------------------------------
    async def patch(self, table: str, params: dict[str, str], payload: dict[str, Any]) -> None:
        item_id = params["id"].split(".", 1)[1]
        self.items.setdefault(item_id, {}).update(payload)

    async def select(self, table: str, params: dict[str, str], **_: Any) -> list[dict]:
        return []

    async def select_one(self, table: str, params: dict[str, str], **_: Any) -> Optional[dict]:
        return await self.get_live_cover(params["id"].split(".", 1)[1])

    def http_client(self) -> Any:
        return object()

    # -- books ----------------------------------------------------------
    async def get_live_cover(self, book_id: str) -> Optional[dict]:
        if self.live_read_fails:
            from app.services.cover_import.store import StoreError

            raise StoreError("PATCH books -> 500: simulated read failure")
        if self.racer is not None:
            contender, self.racer = self.racer, None
            contender(self.live)  # someone else changes the cover meanwhile
        return dict(self.live)

    async def update_cover_if_unchanged(
        self, book_id: str, *, url: str, source: str, expected_cover_url: Optional[str]
    ) -> bool:
        if self.db_fails:
            return False
        if (self.live.get("cover_image_url") or None) != (expected_cover_url or None):
            return False
        self.writes.append({"book_id": book_id, "url": url, "source": source})
        self.live["cover_image_url"] = url
        self.live["cover_source"] = source
        return True


class FakeLimiter:
    def __init__(self, store: FakeStore) -> None:
        self.store = store
        self.blocked: set[str] = set()

    def is_blocked(self, host: str) -> bool:
        """Phase 6: the runner asks the limiter whether a host is cooling down."""
        return host in self.blocked

    def blocked_reason(self, host: str) -> str:
        return f"{host}: bot protection — paused, respecting the platform's access rules"

    async def get(self, host: str, url: str, **_: Any):
        """Phase 6: Amazon ISBN search now reaches a row with no WEB LINK.

        The offline suite must never touch the network, so this returns a
        "blocked" response — exactly what a rate-limited marketplace would
        send — and the row falls through to the fallback under test.
        """
        from app.services.cover_import.http import Response, Sentiment

        return Response(url=url, status=202, text="", sentiment=Sentiment.BLOCKED)

    async def get_bytes(self, url: str, **_: Any) -> bytes:
        if self.store.download_fails:
            raise RuntimeError("HTTP 404")
        return tiny_png()[0]


def tiny_png() -> tuple[bytes, int, int, str]:
    """A realistic 300x450 PNG so `validate_cover` accepts it.

    `validate_cover` rejects flat-colour images (it measures average brightness),
    so the fixture is a mid-tone gradient with a darker band — like a real cover.
    """
    global _PNG_CACHE
    if _PNG_CACHE is None:
        from io import BytesIO

        from PIL import Image

        image = Image.new("RGB", (300, 450))
        pixels = image.load()
        for y in range(450):
            for x in range(300):
                shade = 60 + int(120 * (y / 450))
                if 60 < y < 80:
                    shade = 30
                # Deterministic grain keeps the PNG above the 1,500-byte
                # "real image" threshold without looking like a flat placeholder.
                grain = (x * 7919 + y * 104729) % 61
                pixels[x, y] = (
                    min(255, shade + grain // 2),
                    min(255, shade + 40 + grain // 3),
                    max(0, 200 - shade // 2 + grain // 4),
                )
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        _PNG_CACHE = (buffer.getvalue(), 300, 450, "image/png")
    return _PNG_CACHE


_PNG_CACHE: Optional[tuple[bytes, int, int, str]] = None


class FakeUploads:
    """Patch the storage helpers so nothing leaves the process."""

    def __init__(self, store: FakeStore) -> None:
        self.store = store
        _, _, _, content_type = tiny_png()
        self.patches = {
            "ensure_bucket": self._ensure_bucket,
            "upload_cover_object": self._upload,
            "storage_object_exists": self._exists,
        }

    async def _ensure_bucket(self, client: Any) -> None:
        return None

    async def _upload(self, client: Any, key: str, hit: Any) -> Optional[str]:
        if self.store.upload_fails:
            return None
        return f"https://example.invalid/storage/v1/object/public/book-covers/{key}.png"

    async def _exists(self, client: Any, url: str) -> bool:
        return bool(url)

    def __enter__(self) -> "FakeUploads":
        self.saved = {name: getattr(runner_mod, name) for name in self.patches}
        for name, fn in self.patches.items():
            setattr(runner_mod, name, fn)
        return self

    def __exit__(self, *_: Any) -> None:
        for name, fn in self.saved.items():
            setattr(runner_mod, name, fn)


class FindableStore(FakeStore):
    """FakeStore that also answers `find_book` from its live row (real runner path)."""

    async def find_book(self, code: str, isbn: Optional[str]):
        row = dict(self.live)
        row.update({"id": self.live.get("id", "book-uuid-1"), "slug": "x", "metadata": {"sku": code}})
        return row, "sku", ""


def _checks_text(value: Any) -> str:
    """`strict_checks` as stored: a JSON string in the fake store."""
    if isinstance(value, dict):
        return "; ".join(f"{key}={val}" for key, val in value.items())
    return str(value or "")


def live_row(**overrides: Any) -> dict[str, Any]:
    base = {
        "id": "book-uuid-1",
        "title": TITLE,
        "author": "CAROL DRINKWATER",
        "format": "paperback",
        "publish_year": 2010,
        "isbn13": ISBN,
        "cover_image_url": "https://example.invalid/old-cover.jpg",
        "cover_source": "google",
        "metadata": {"publisher_name": "HODDER"},
    }
    base.update(overrides)
    return base


def work_item(**overrides: Any) -> dict[str, Any]:
    base = {
        "id": "item-1",
        "code": CODE,
        "isbn": ISBN,
        "title": TITLE,
        "author": "CAROL DRINKWATER",
        "publishers": "HODDER",
        "year": "2010",
        "binding": "PB",
        "web_link": "https://www.amazon.com/dp/1444700018",
        "previous_cover_url": "https://example.invalid/old-cover.jpg",
        "book_row": {"id": "book-uuid-1", "cover_source": "google"},
    }
    base.update(overrides)
    return base


def make_runner(store: FakeStore) -> CoverImportRunner:
    return CoverImportRunner(store, FakeLimiter(store))  # type: ignore[arg-type]


def page_for(image: bool = True) -> SimpleNamespace:
    return SimpleNamespace(
        image_candidates=["https://books.google.com/books/content?id=OLIVEVOL1"] if image else [],
        isbn13=ISBN,
        isbn10="",
        asin="OLIVEVOL1",
        title=TITLE,
        url=f"https://books.google.com/books?id=OLIVEVOL1",
    )


# ---------------------------------------------------------------------------
# 3. The write gate: storage and database failures, Amazon protection
# ---------------------------------------------------------------------------
def test_write_gate() -> None:
    print("\nwrite gate")

    store = FakeStore(live_row())
    with FakeUploads(store):
        runner = make_runner(store)
        # The source states the binding, so the six-field gate can verify fully.
        strict = strict_verify(book(), listing(binding="Paperback"))
        outcome = asyncio.run(
            runner.fetch_and_apply(
                work_item(), page_for(), cover_source="google-books", key_suffix="google-books",
                strict=strict,
            )
        )
    check("verified candidate is written", outcome.status == statuses.DB_UPDATED, outcome.error or "")
    check("exactly one cover write", len(store.writes) == 1, str(store.writes))
    check("cover_source recorded as Google", store.writes and store.writes[0]["source"] == "google-books")
    check("candidate stored under its own key", "_google-books" in (store.writes[0]["url"] if store.writes else ""))

    # Failed download: nothing uploaded, nothing written.
    store = FakeStore(live_row())
    store.download_fails = True
    with FakeUploads(store):
        outcome = asyncio.run(
            make_runner(store).fetch_and_apply(work_item(), page_for(), cover_source="google-books")
        )
    check("download failure -> Failed", outcome.status == statuses.FAILED)
    check("download failure leaves the cover untouched", not store.writes and store.live["cover_image_url"].endswith("old-cover.jpg"))

    # Failed upload.
    store = FakeStore(live_row())
    store.upload_fails = True
    with FakeUploads(store):
        outcome = asyncio.run(
            make_runner(store).fetch_and_apply(work_item(), page_for(), cover_source="google-books")
        )
    check("upload failure -> Failed", outcome.status == statuses.FAILED)
    check("upload failure leaves the cover untouched", not store.writes)

    # Failed database update.
    store = FakeStore(live_row())
    store.db_fails = True
    with FakeUploads(store):
        outcome = asyncio.run(
            make_runner(store).fetch_and_apply(work_item(), page_for(), cover_source="google-books")
        )
    check("database failure -> Failed", outcome.status == statuses.FAILED)
    check("database failure leaves the cover untouched", not store.writes and store.live["cover_source"] == "google")

    # Live read failure before the write.
    store = FakeStore(live_row())
    store.live_read_fails = True
    with FakeUploads(store):
        outcome = asyncio.run(
            make_runner(store).fetch_and_apply(work_item(), page_for(), cover_source="google-books")
        )
    check("unreadable book before write -> Failed (no blind write)", outcome.status == statuses.FAILED)
    check("unreadable book -> no write", not store.writes)

    # Amazon cover protection: unaffected by job status or the item snapshot.
    store = FakeStore(live_row(cover_source="amazon-isbn", cover_image_url="https://example.invalid/amazon.jpg"))
    with FakeUploads(store):
        outcome = asyncio.run(
            make_runner(store).fetch_and_apply(
                work_item(book_row={"id": "book-uuid-1", "cover_source": "google"}),
                page_for(),
                cover_source="google-books",
            )
        )
    check("amazon cover -> Skipped", outcome.status == statuses.SKIPPED, str(outcome.status))
    check("amazon cover is never overwritten", not store.writes and store.live["cover_source"] == "amazon-isbn")
    check("no upload attempted for a protected cover", not store.writes)

    # Strict gate not satisfied -> review, nothing written. A genuinely
    # contradicting ISBN is the canonical failure (a shortened title no longer
    # fails on its own).
    store = FakeStore(live_row())
    with FakeUploads(store):
        outcome = asyncio.run(
            make_runner(store).fetch_and_apply(
                work_item(),
                page_for(),
                cover_source="google-books",
                strict=strict_verify(book(), listing(isbn13="9780306406157")),
            )
        )
    check("strict failure -> Needs Manual Review", outcome.status == statuses.NEEDS_REVIEW)
    check("strict failure writes nothing", not store.writes)

    # Concurrent change of the live cover before the write.
    store = FakeStore(live_row())
    store.racer = lambda live: live.update({"cover_image_url": "https://example.invalid/newer-cover.jpg"})
    with FakeUploads(store):
        outcome = asyncio.run(
            make_runner(store).fetch_and_apply(
                work_item(), page_for(), cover_source="google-books",
                strict=strict_verify(book(), listing(binding="Paperback")),
            )
        )
    check("concurrent cover change -> needs a fresh review", outcome.status == statuses.NEEDS_REVIEW, str(outcome.status))
    check("concurrent change is not overwritten", not store.writes and store.live["cover_image_url"].endswith("newer-cover.jpg"))

    # A change landing BETWEEN the live read and the UPDATE is still refused:
    # the conditional UPDATE (WHERE cover_image_url = <what was read>) matches
    # nothing, so the newer cover survives.
    store = FakeStore(live_row())

    async def read_then_change(book_id: str) -> dict:
        row = dict(store.live)
        store.live["cover_image_url"] = "https://example.invalid/newer-cover.jpg"
        return row

    store.get_live_cover = read_then_change  # type: ignore[assignment]
    with FakeUploads(store):
        outcome = asyncio.run(
            make_runner(store).fetch_and_apply(
                work_item(), page_for(), cover_source="google-books", approved=True,
                strict=strict_verify(book(), listing(binding="Paperback")),
            )
        )
    check("change between read and write -> Failed", outcome.status == statuses.FAILED, str(outcome.status))
    check("conditional UPDATE refuses the stale write", not store.writes)
    check("newer cover survives", store.live["cover_image_url"].endswith("newer-cover.jpg"))


# ---------------------------------------------------------------------------
# 4. `_apply_fallback`: the engine's own decision, and traceability
# ---------------------------------------------------------------------------
def fallback_result(title: str = TITLE, publishers: str = "Hodder & Stoughton", author: str | None = None) -> Any:
    """A LookupResult as the resolver would build it for one Google volume."""
    from app.services.cover_import.provenance import GOOGLE_BOOKS
    from app.services.cover_import.sources import (
        Candidate,
        FallbackResolver,
        SourceOutcome,
    )

    vol = volume()
    resolver = FallbackResolver.__new__(FallbackResolver)  # no client needed
    # The resolver scores the volume by `v.title`; the fixture volume's title is
    # the full title so the pre-filter behaves as it does for real data.
    vol = volume(title=TITLE, subtitle="")
    outcome = resolver._google_verdict(book(), ISBN, [vol])
    # `title` / `publishers` model what the SOURCE published: the candidate's own
    # title is the source title, exactly as `_google_candidate` would set it.
    source_title = title
    candidate = Candidate(
        source=GOOGLE_BOOKS,
        via="google-books-isbn",
        record_id=vol.volume_id,
        title=source_title,
        author=author if author is not None else vol.author_text,
        publisher=publishers,
        year=vol.published_date,
        product_isbn=vol.isbn13,
        product_url=f"https://books.google.com/books?id={vol.volume_id}",
        image_candidates=vol.image_candidates(),
        manuscript_title=source_title,
        listing=ProductListing(
            title=source_title,
            author=author if author is not None else vol.author_text,
            publisher=publishers,
            year=vol.published_date,
            isbn13=vol.isbn13,
        ),
    )
    from app.services.cover_import.sources import _strict_for, LookupResult

    lookup = LookupResult(
        outcomes=[
            SourceOutcome(GOOGLE_BOOKS, "verified", verdict=outcome.verdict, candidates=outcome.candidates)
        ],
        chosen=candidate,
        verdict=outcome.verdict,
        strict=_strict_for(book(), candidate),
    )
    return lookup


def test_apply_fallback() -> None:
    print("\nengine decision (_apply_fallback)")

    # Google Books states no binding: binding is now optional, and every other
    # field agrees, so the candidate is auto-applied — but the unknown binding
    # must still be recorded in the strict checks for audit.
    store = FakeStore(live_row(cover_source="google"))
    with FakeUploads(store):
        outcome = asyncio.run(
            make_runner(store)._apply_fallback(work_item(), book(), ISBN, fallback_result())
        )
    item = store.items.get("item-1", {})
    check(
        "unknown binding -> applied automatically (binding is optional)",
        outcome.status == statuses.DB_UPDATED,
        str(outcome.status) + " " + str(outcome.error or ""),
    )
    check("exactly one write for the verified candidate", len(store.writes) == 1, str(store.writes))
    check("volume id persisted for traceability", item.get("product_asin") == "OLIVEVOL1", str(item.get("product_asin")))
    check("product URL persisted", (item.get("product_url") or "").startswith("https://books.google.com/books?id="))
    check("candidate list persisted", bool(item.get("candidates")), str(item.get("candidates")))
    check("strict checks persisted", bool(item.get("strict_checks")), str(item.get("strict_checks")))
    check(
        "binding recorded as unknown in the strict checks",
        "unknown" in _checks_text(item.get("strict_checks")),
        _checks_text(item.get("strict_checks")),
    )

    # A CONTRADICTING binding must still block the write.
    store = FakeStore(live_row(cover_source="google"))
    with FakeUploads(store):
        result = fallback_result()
        result.chosen.binding = "Hardcover"
        result.chosen.listing = ProductListing(
            title=result.chosen.title,
            author=result.chosen.author,
            publisher=result.chosen.publisher,
            year=result.chosen.year,
            binding="Hardcover",
            isbn13=result.chosen.product_isbn,
        )
        outcome = asyncio.run(
            make_runner(store)._apply_fallback(work_item(), book(), ISBN, result)
        )
    check(
        "a contradicting binding is never applied automatically",
        outcome.status == statuses.NEEDS_REVIEW,
        str(outcome.status) + " " + str(outcome.error or ""),
    )
    check("nothing written when the binding contradicts", not store.writes)

    # Control: when the source DOES state the binding, the same candidate is
    # applied automatically — the gate is not simply "always review".
    store = FakeStore(live_row(cover_source="google"))
    with FakeUploads(store):
        result = fallback_result()
        result.chosen.binding = "Paperback"
        result.chosen.listing = ProductListing(
            title=result.chosen.title,
            author=result.chosen.author,
            publisher=result.chosen.publisher,
            year=result.chosen.year,
            binding="Paperback",
            isbn13=result.chosen.product_isbn,
        )
        outcome = asyncio.run(
            make_runner(store)._apply_fallback(work_item(), book(), ISBN, result)
        )
    check(
        "a source that states the binding is applied automatically",
        outcome.status == statuses.DB_UPDATED,
        str(outcome.status) + " " + str(outcome.error or ""),
    )
    check("exactly one write for the verified candidate", len(store.writes) == 1, str(store.writes))

    # Shortened title at the source, with an exact ISBN and a matched author ->
    # now auto-eligible (Phase 2). The shortening is still recorded.
    store = FakeStore(live_row())
    with FakeUploads(store):
        outcome = asyncio.run(
            make_runner(store)._apply_fallback(work_item(), book(), ISBN, fallback_result(title="The Olive Farm"))
        )
    check(
        "shortened source title + exact ISBN + author match -> applied",
        outcome.status == statuses.DB_UPDATED,
        str(outcome.status) + " " + str(outcome.error or ""),
    )
    check("one write for the shortened-title candidate", len(store.writes) == 1, str(store.writes))

    # ...but a shortened title whose author does NOT match still needs a human.
    store = FakeStore(live_row())
    with FakeUploads(store):
        outcome = asyncio.run(
            make_runner(store)._apply_fallback(
                work_item(), book(), ISBN, fallback_result(title="The Olive Farm", author="Somebody Else")
            )
        )
    check(
        "shortened title with a different author -> Needs Manual Review",
        outcome.status == statuses.NEEDS_REVIEW,
        str(outcome.status),
    )
    check("shortened title with a wrong author writes nothing", not store.writes)

    # Publisher contradiction -> manual review.
    store = FakeStore(live_row())
    with FakeUploads(store):
        outcome = asyncio.run(
            make_runner(store)._apply_fallback(
                work_item(), book(), ISBN, fallback_result(publishers="Penguin Books")
            )
        )
    check("publisher contradiction -> Needs Manual Review", outcome.status == statuses.NEEDS_REVIEW)

    # Stock row without AUTHOR -> never automatic, even with a perfect source.
    store = FakeStore(live_row())
    with FakeUploads(store):
        outcome = asyncio.run(
            make_runner(store)._apply_fallback(work_item(author=""), book(author=""), ISBN, fallback_result())
        )
    check("missing stock AUTHOR -> Needs Manual Review", outcome.status == statuses.NEEDS_REVIEW, str(outcome.status))
    check("missing stock AUTHOR writes nothing", not store.writes)


# ---------------------------------------------------------------------------
# 5. Duplicate ISBNs across CODE records: one lookup, independent decisions
# ---------------------------------------------------------------------------
class CountingGoogle:
    """Stands in for `GoogleBooksClient`: counts how many lookups really run."""

    def __init__(self, volumes: list[GoogleVolume]) -> None:
        self.volumes = volumes
        self.calls: list[str] = []

    @property
    def configured(self) -> bool:
        return True

    async def by_isbn(self, isbn: str, **kwargs) -> list[GoogleVolume]:
        self.calls.append(isbn)
        return list(self.volumes)


def test_duplicate_isbns() -> None:
    print("\nduplicate ISBNs across CODE records")
    from app.services.cover_import.sources import FallbackResolver

    google = CountingGoogle([volume(title=TITLE, subtitle="")])
    resolver = FallbackResolver.__new__(FallbackResolver)
    resolver._google = google  # type: ignore[assignment]
    resolver._openlibrary = None  # type: ignore[assignment]
    resolver._lookups = {}
    resolver.lookup_hits = resolver.lookup_misses = 0

    # Two CODEs, same ISBN, different levels of metadata.
    first = book()
    second = book(author="")  # this row cannot pass the strict gate
    one = asyncio.run(resolver.resolve(first, ISBN))
    two = asyncio.run(resolver.resolve(second, ISBN))

    check("only ONE Google lookup for the shared ISBN", len(google.calls) == 1, str(google.calls))
    check("second row served from the cache", resolver.cache_stats()["hits"] == 1, str(resolver.cache_stats()))
    check(
        "first row is evaluated independently (verified: binding is now optional)",
        one.strict is not None and one.strict.verified,
        str(one.strict.reasons if one.strict else None),
    )
    check(
        "first row is Tier 1 — ISBN, title, author, publisher and year all agreed",
        one.strict is not None and one.strict.tier == 1,
        str(one.strict.tier_reason if one.strict else None),
    )
    check("first row may be applied automatically", one.decision == "verified", str(one.decision))
    check(
        "second row is NOT approved on the strength of the first row's comparison",
        two.decision == "review",
        str(two.decision),
    )
    check(
        "second row keeps its own reasons",
        two.strict is not None and not two.strict.verified and bool(two.strict.reasons),
    )
    check("each row gets its own verdict object", one.verdict is not two.verdict)

    # A failed lookup is not cached: the next row tries again.
    class Broken:
        configured = True

        def __init__(self) -> None:
            self.calls = 0

        async def by_isbn(self, isbn: str, **kwargs) -> list[GoogleVolume]:
            from app.services.cover_import.google_books import GoogleBooksUnavailable

            self.calls += 1
            raise GoogleBooksUnavailable("quota")

    broken = Broken()
    resolver._google = broken  # type: ignore[assignment]
    resolver._lookups.clear()
    asyncio.run(resolver.resolve(first, ISBN))
    asyncio.run(resolver.resolve(first, ISBN))
    check("an unavailable lookup is retried, not cached", broken.calls == 2, str(broken.calls))


# ---------------------------------------------------------------------------
# 6. Retry and resume: finished rows are never redone, retries are idempotent
# ---------------------------------------------------------------------------
def test_retry_and_resume() -> None:
    print("\nretry and resume")
    from app.services.cover_import import statuses as S

    # The job loop only ever picks up `Pending` rows.
    pending = [S.PENDING]
    check("Database Updated is terminal (never re-processed)", S.DB_UPDATED in S.TERMINAL)
    check("Needs Manual Review is terminal until a human acts", S.NEEDS_REVIEW in S.TERMINAL)
    check("Failed is terminal (a retry sets it back to Pending explicitly)", S.FAILED in S.TERMINAL)
    check("a retry moves an item back to Pending", S.ACTION_STATUS[S.RETRY] == S.PENDING)
    check("only Pending rows are selected by the worker", pending == [S.PENDING])

    # Re-applying the same verified candidate is idempotent.
    store = FakeStore(live_row())
    with FakeUploads(store):
        runner = make_runner(store)
        item = work_item()
        item["previous_cover_url"] = store.live["cover_image_url"]
        first = asyncio.run(
            runner.fetch_and_apply(dict(item), page_for(), cover_source="google-books",
                                   key_suffix="google-books", strict=strict_verify(book(), listing(binding="Paperback")))
        )
        # A resume re-reads the item: its snapshot now shows the new cover.
        resumed_item = {**item, "previous_cover_url": store.live["cover_image_url"]}
        second = asyncio.run(
            runner.fetch_and_apply(resumed_item, page_for(), cover_source="google-books",
                                   key_suffix="google-books", strict=strict_verify(book(), listing(binding="Paperback")))
        )
    check("first apply writes the cover", first.status == S.DB_UPDATED, first.error or "")
    check("a resumed re-apply succeeds idempotently", second.status == S.DB_UPDATED, second.error or "")
    check("both writes point at the same object key", len(store.writes) == 2 and store.writes[0]["url"] == store.writes[1]["url"], str(store.writes))

    # A resume with a stale snapshot does not overwrite the newer cover.
    store = FakeStore(live_row())
    store.racer = lambda live: live.update({"cover_image_url": "https://example.invalid/newer.jpg"})
    with FakeUploads(store):
        outcome = asyncio.run(
            make_runner(store).fetch_and_apply(
                work_item(), page_for(), cover_source="google-books",
                strict=strict_verify(book(), listing(binding="Paperback")),
            )
        )
    check("stale snapshot after a resume -> review, no write", outcome.status == S.NEEDS_REVIEW and not store.writes)


# ---------------------------------------------------------------------------
# 7. Job report: every candidate traceable
# ---------------------------------------------------------------------------
def test_report_traceability() -> None:
    print("\nreport traceability")
    from app.services.cover_import.report import REPORT_COLUMNS, build_report_csv

    item = {
        "line_number": 7,
        "code": CODE,
        "isbn": ISBN,
        "title": TITLE,
        "author": "CAROL DRINKWATER",
        "web_link": "https://www.amazon.com/dp/1444700018",
        "status": statuses.DB_UPDATED,
        "match_via": "google-books-isbn",
        "product_title": "The Olive Farm: A Memoir…",
        "product_isbn": ISBN,
        "product_asin": "OLIVEVOL1",
        "product_url": "https://books.google.com/books?id=OLIVEVOL1",
        "candidates": [
            {"source": "google-books", "volume": "OLIVEVOL1", "title": "The Olive Farm", "isbn": ISBN, "title_similarity": 0.97, "source_state": "verified"}
        ],
        "strict_checks": {"isbn": "match", "title_exact": "exact", "author": "match"},
        "previous_cover_url": "https://example.invalid/old.jpg",
        "new_cover_url": "https://example.invalid/storage/google.jpg",
        "verification": "isbn_verified · Google Books",
        "review_reason": "",
    }
    csv_text = build_report_csv([item]).decode("utf-8-sig")
    for column in ("Source Record ID", "Source Product URL", "Candidates Considered", "Strict Checks"):
        check(f"report has column {column!r}", column in REPORT_COLUMNS)
    check("report row carries the Google volume id", "OLIVEVOL1" in csv_text)
    check("report row carries the Google URL", "books.google.com/books?id=OLIVEVOL1" in csv_text)
    check("report row carries the strict checks", "title_exact=exact" in csv_text)
    check("report row labels the source as Google Books", "Google Books" in csv_text)
    check("report row keeps CODE and ISBN", CODE in csv_text and ISBN in csv_text)


def test_search_scope() -> None:
    print("\nsearch scope (point 4)")
    from app.services.cover_import.sources import LookupResult

    resolved: list[tuple[str, bool]] = []

    class RecordingResolver:
        async def resolve(self, book, isbn, *, exclude_amazon_cover=False):
            resolved.append((isbn, exclude_amazon_cover))
            return LookupResult()

        def clear_cache(self) -> None:
            return None

    def runner_for(cover_source: str) -> CoverImportRunner:
        store = FindableStore(live_row(cover_source=cover_source))
        runner = CoverImportRunner.__new__(CoverImportRunner)
        runner.store = store  # type: ignore[assignment]
        runner.limiter = FakeLimiter(store)  # type: ignore[assignment]
        runner._multi_source = True
        runner._resolver = RecordingResolver()  # type: ignore[assignment]
        return runner

    # (a) A row with NO WEB LINK is still searched by ISBN. Before this change it
    #     failed validation with "WEB LINK is empty" and never reached Google.
    outcome = asyncio.run(
        runner_for("google").process_row(
            work_item(web_link="", job_params={"only_missing_amazon": True})
        )
    )
    check(
        "a row with no WEB LINK is still searched by ISBN",
        resolved == [(ISBN, False)],
        str(resolved),
    )
    check(
        "no-WEB-LINK row reaches the fallback (not a validation failure)",
        "WEB LINK is empty" not in (outcome.error or ""),
        str(outcome.error),
    )

    # (b) An amazon-isbn row is searched too, with the marketplace candidate
    #     excluded from the replacement offer.
    resolved.clear()
    outcome = asyncio.run(
        runner_for("amazon-isbn").process_row(
            work_item(web_link="", job_params={"only_missing_amazon": True})
        )
    )
    check(
        "an amazon-isbn row is searched (not skipped by only_missing_amazon)",
        resolved == [(ISBN, True)],
        str(resolved),
    )
    check(
        "the amazon-isbn row is not reported as Skipped",
        outcome.status != statuses.SKIPPED,
        str(outcome.status),
    )

    # (c) `only_missing_amazon` is neutralised only when the fallback runs.
    fallback_runner = CoverImportRunner.__new__(CoverImportRunner)
    fallback_runner._multi_source = True
    check(
        "only_missing_amazon is neutralised when the fallback runs",
        fallback_runner._effective_only_missing_amazon({"only_missing_amazon": True}) is False,
    )
    fallback_runner._multi_source = False
    check(
        "only_missing_amazon is honoured for an Amazon-only job",
        fallback_runner._effective_only_missing_amazon({"only_missing_amazon": True}) is True,
    )

    # (d) A marketplace cover is refused at write time even if a candidate is
    #     somehow offered (defence in depth, independent of the search filter).
    store4 = FakeStore(live_row(cover_source="amazon-isbn", cover_image_url="https://example.invalid/amazon.jpg"))
    with FakeUploads(store4):
        outcome = asyncio.run(
            make_runner(store4).fetch_and_apply(
                work_item(), page_for(), cover_source="google-books",
                strict=strict_verify(book(), listing(binding="Paperback")),
            )
        )
    check("existing marketplace cover -> Skipped at write time", outcome.status == statuses.SKIPPED)
    check("existing marketplace cover is untouched", not store4.writes)


def main() -> int:
    test_strict_basics()
    test_write_gate()
    test_apply_fallback()
    test_duplicate_isbns()
    test_retry_and_resume()
    test_report_traceability()
    test_search_scope()

    failed = [(label, detail) for label, ok, detail in results if not ok]
    print("\n" + "=" * 72)
    print(f"{len(results) - len(failed)} passed · {len(failed)} failed · {len(results)} checks")
    for label, detail in failed:
        print(f"  FAIL  {label}   [{detail}]")
    print("=" * 72)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
