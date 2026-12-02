"""Discover a source listing + cover for books whose stock row has no WEB LINK.

READ-ONLY. This script never writes to Supabase. It produces reports only.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.discover_missing_source_books ^
        --csv "<path>" --limit 40 --verbose

Design rules (they mirror the task brief):
  * Only books that (a) appear in the CSV with no WEB LINK and (b) actually exist
    on the website are considered. Everything else is ignored.
  * Sources are asked in priority order and must *state the ISBN*:
      1. Open Library edition (free, no quota)
      2. Google Books API by ISBN (counts against GOOGLE_BOOKS_DAILY_LIMIT)
    Publisher sites, Readings, Liberty, Ketab.pk and Paramount have no public
    catalogue API, so they cannot be queried mechanically; books that need them
    are reported as "no reliable source found" rather than guessed at.
  * A cover only counts if it downloads, is a real cover-shaped image, and the
    listing's ISBN matches. No placeholders, no unrelated artwork.
  * Results are cached on disk per ISBN, so re-running never re-queries.
  * Network failures are recorded as "error", never as "not found".
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import io
import json
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
from PIL import Image  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.services.cover_import.google_books import (  # noqa: E402
    GoogleBooksClient,
    GoogleBooksUnavailable,
)
from app.services.cover_import.openlibrary import (  # noqa: E402
    OpenLibraryClient,
    OpenLibraryUnavailable,
)
from app.services.cover_pipeline import (  # noqa: E402
    GOOGLE_STUB_MAX_BYTES,
    validate_image,
)
from scripts.compare_stock_csv import (  # noqa: E402
    book_isbn_variants,
    fetch_books,
    normalise_isbn,
    title_author_key,
)

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
CACHE = DOCS / ".missing-source-cache.json"
BATCH_STATE = DOCS / ".missing-source-batch.json"

# Outcomes
FOUND_LISTING_AND_COVER = "found_listing_and_cover"
FOUND_LISTING_ONLY = "found_listing_no_cover"
NO_SOURCE = "no_reliable_source"
AMBIGUOUS = "ambiguous_title_match"
ERROR = "network_or_technical_error"
QUOTA_BLOCKED = "not_checked_quota_exhausted"


@dataclass
class Target:
    row_index: int
    isbn_raw: str
    isbn13: str
    title: str
    author: str
    publisher: str
    category: str
    subject: str
    code: str
    book_ids: list[str] = field(default_factory=list)


@dataclass
class Outcome:
    isbn: str
    title: str
    author: str
    publisher: str
    status: str = ""
    source_name: str = ""
    source_url: str = ""
    cover_url: str = ""
    cover_detail: str = ""
    notes: str = ""
    book_ids: list[str] = field(default_factory=list)


class Budget:
    """Same discipline as the production client: hard cap, 1s spacing."""

    def __init__(self) -> None:
        self.limit = int(settings.google_books_daily_limit)
        self.used = 0
        self.last = 0.0
        self.exhausted = False

    async def acquire(self) -> None:
        if self.used >= self.limit:
            self.exhausted = True
            raise GoogleBooksUnavailable(f"audit budget spent ({self.limit})")
        wait = 1.0 - (time.time() - self.last)
        if wait > 0:
            await asyncio.sleep(wait)
        self.used += 1
        self.last = time.time()


async def check_image(client: httpx.AsyncClient, url: str) -> tuple[bool, str]:
    res = await client.get(url, follow_redirects=True)
    if res.status_code != 200:
        return False, f"HTTP {res.status_code}"
    data = res.content
    if "books.google" in url and len(data) <= GOOGLE_STUB_MAX_BYTES:
        return False, "Google 'no cover' stub"
    ctype = validate_image(data, url)
    if not ctype:
        return False, "not a usable image"
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            width, height = img.size
    except Exception:  # noqa: BLE001
        return False, "image did not decode"
    if width < 60 or height < 60:
        return False, f"too small ({width}x{height})"
    ratio = width / height if height else 0
    if not (0.4 <= ratio <= 1.1):
        return False, f"not cover-shaped ({width}x{height})"
    return True, f"{width}x{height} {ctype}"


def load_targets(csv_path: Path) -> list[Target]:
    """CSV rows with no WEB LINK that also exist on the website."""
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        raw_rows = list(csv.DictReader(handle))

    books = fetch_books()
    by_isbn: dict[str, list[str]] = {}
    by_title: dict[str, list[str]] = {}
    for book in books:
        for norm, _ in book_isbn_variants(book):
            by_isbn.setdefault(norm, []).append(book.id)
        by_title.setdefault(title_author_key(book.title, book.author), []).append(book.id)

    targets: list[Target] = []
    for index, raw in enumerate(raw_rows):
        title = (raw.get("TITLE") or "").strip()
        isbn_raw = (raw.get("ISBN") or "").strip()
        if not title and not isbn_raw:
            continue
        if (raw.get("WEB LINK") or "").strip():
            continue  # already has a source link — never touch
        norm, status = normalise_isbn(isbn_raw)
        ids = by_isbn.get(norm) if status in ("isbn13", "isbn10") else None
        if not ids:
            ids = by_title.get(title_author_key(title, raw.get("AUTHOR"))) or None
        if not ids:
            continue  # not on the website — nothing to update
        targets.append(
            Target(
                row_index=index,
                isbn_raw=isbn_raw,
                isbn13=norm,
                title=title,
                author=(raw.get("AUTHOR") or "").strip(),
                publisher=(raw.get("PUBLISHERS") or "").strip(),
                category=(raw.get("CATEGORY") or "").strip(),
                subject=(raw.get("SUBJECT") or "").strip(),
                code=(raw.get("CODE") or "").strip(),
                book_ids=list(dict.fromkeys(ids)),
            )
        )
    return targets


async def discover_one(
    target: Target,
    client: httpx.AsyncClient,
    google: GoogleBooksClient,
    budget: Budget,
    openlibrary: OpenLibraryClient,
) -> Outcome:
    out = Outcome(
        isbn=target.isbn13 or target.isbn_raw,
        title=target.title,
        author=target.author,
        publisher=target.publisher,
        book_ids=target.book_ids,
    )
    if not target.isbn13:
        out.status = NO_SOURCE
        out.notes = "no valid ISBN; ISBN-stated sources cannot be asked"
        return out

    errors: list[str] = []
    disabled_sources: list[str] = []

    # 1) Open Library by ISBN — free, no quota. Optional source: if the project
    #    has it switched off, that is a *configuration* fact, not a failure, and
    #    it must not stop Google from being asked.
    try:
        edition = await openlibrary.by_isbn(target.isbn13)
        if edition is not None:
            covers = edition.image_candidates()
            for url in covers:
                try:
                    ok, detail = await check_image(client, url)
                except httpx.HTTPError as exc:
                    errors.append(f"openlibrary image: {type(exc).__name__}")
                    continue
                if ok:
                    out.status = FOUND_LISTING_AND_COVER
                    out.source_name = "openlibrary"
                    out.source_url = f"https://openlibrary.org/isbn/{target.isbn13}"
                    out.cover_url = url
                    out.cover_detail = detail
                    return out
            out.status = FOUND_LISTING_ONLY
            out.source_name = "openlibrary"
            out.source_url = f"https://openlibrary.org/isbn/{target.isbn13}"
            out.notes = (
                f"edition lists {len(covers)} cover id(s), none usable"
                if covers
                else "edition has no cover"
            )
            return out
        # edition is None -> Open Library has no record for this ISBN
    except OpenLibraryUnavailable as exc:
        text = str(exc)
        if "disabled" in text.lower():
            disabled_sources.append("openlibrary (disabled in config)")
        else:
            errors.append(f"openlibrary: {exc}")

    # 2) Google Books API by ISBN — budgeted.
    try:
        await budget.acquire()
        volumes = await google.by_isbn(target.isbn13)
    except GoogleBooksUnavailable as exc:
        if "budget" in str(exc).lower():
            # Daily quota spent: the book was NOT checked. Never call that
            # "no source", and never persist it — it must be retried tomorrow.
            out.status = QUOTA_BLOCKED
            out.notes = str(exc)
            return out
        errors.append(f"google: {exc}")
        out.status = ERROR
        out.notes = "; ".join(errors)[:300]
        return out

    same_isbn = [v for v in volumes if target.isbn13 in {v.isbn13, v.isbn10}]
    if not same_isbn:
        if errors:
            out.status = ERROR
            out.notes = "; ".join(errors)[:300]
        else:
            out.status = NO_SOURCE
            note = "no Google volume states this ISBN"
            if disabled_sources:
                note += f"; {', '.join(disabled_sources)}"
            out.notes = note
        return out

    for volume in same_isbn:
        for url in volume.image_candidates():
            try:
                ok, detail = await check_image(client, url)
            except httpx.HTTPError as exc:
                errors.append(f"google image: {type(exc).__name__}")
                continue
            if ok:
                out.status = FOUND_LISTING_AND_COVER
                out.source_name = "google-books"
                out.source_url = f"https://books.google.com/books?vid=ISBN{target.isbn13}"
                out.cover_url = url
                out.cover_detail = detail
                return out
        out.status = FOUND_LISTING_ONLY
        out.source_name = "google-books"
        out.source_url = f"https://books.google.com/books?vid=ISBN{target.isbn13}"
        out.notes = "volume states the ISBN but exposes no usable cover image"
        return out

    out.status = NO_SOURCE
    out.notes = "no usable listing found"
    return out


def load_cache() -> dict[str, dict[str, Any]]:
    if CACHE.exists():
        try:
            return json.loads(CACHE.read_text(encoding="utf-8"))
        except ValueError:
            return {}
    return {}


def save_cache(cache: dict[str, dict[str, Any]]) -> None:
    CACHE.write_text(json.dumps(cache, indent=1, ensure_ascii=False), encoding="utf-8")


def write_reports(outcomes: list[Outcome], total_targets: int) -> dict[str, Path]:
    DOCS.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}

    updated_fields = ["isbn", "title", "author", "publisher", "source_name",
                      "source_url", "cover_url", "cover_detail", "book_ids", "notes"]
    p = DOCS / "missing-source-books-updated.csv"
    with p.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=updated_fields, extrasaction="ignore")
        writer.writeheader()
        for o in outcomes:
            if o.status == FOUND_LISTING_AND_COVER:
                row = asdict(o)
                row["book_ids"] = ";".join(o.book_ids)
                writer.writerow(row)
    paths["updated"] = p

    p = DOCS / "missing-source-books-unresolved.csv"
    with p.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=updated_fields, extrasaction="ignore")
        writer.writeheader()
        for o in outcomes:
            if o.status != FOUND_LISTING_AND_COVER:
                row = asdict(o)
                row["book_ids"] = ";".join(o.book_ids)
                row["notes"] = f"[{o.status}] {o.notes}"
                writer.writerow(row)
    paths["unresolved"] = p

    counts = {
        "total_targets": total_targets,
        "processed": len(outcomes),
        FOUND_LISTING_AND_COVER: sum(
            1 for o in outcomes if o.status == FOUND_LISTING_AND_COVER
        ),
        FOUND_LISTING_ONLY: sum(1 for o in outcomes if o.status == FOUND_LISTING_ONLY),
        NO_SOURCE: sum(1 for o in outcomes if o.status == NO_SOURCE),
        AMBIGUOUS: sum(1 for o in outcomes if o.status == AMBIGUOUS),
        ERROR: sum(1 for o in outcomes if o.status == ERROR),
        QUOTA_BLOCKED: sum(1 for o in outcomes if o.status == QUOTA_BLOCKED),
    }
    src: dict[str, int] = {}
    for o in outcomes:
        if o.status == FOUND_LISTING_AND_COVER:
            src[o.source_name] = src.get(o.source_name, 0) + 1
    counts["by_source"] = src

    p = DOCS / ".missing-source-summary.json"
    p.write_text(json.dumps(counts, indent=2), encoding="utf-8")
    paths["summary"] = p
    return paths


async def main_async(args: argparse.Namespace) -> int:
    print(f"Open Library enabled: {settings.cover_fallback_openlibrary_enabled}")
    print(f"Google daily limit:   {settings.google_books_daily_limit}")

    targets = load_targets(Path(args.csv))
    print(f"targets (no WEB LINK, on website): {len(targets)}")

    cache = load_cache()
    print(f"cached outcomes: {len(cache)}")

    pending = [t for t in targets if (t.isbn13 or t.isbn_raw) not in cache]
    print(f"still to query: {len(pending)}")
    if args.limit:
        pending = pending[: args.limit]
        print(f"limited to {len(pending)} this batch")

    budget = Budget()
    blocked_now = 0
    headers = {"User-Agent": "AlliedBookCoSourceDiscovery/1.0"}
    timeout = httpx.Timeout(20.0, connect=8.0)

    async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
        google = GoogleBooksClient(client)
        openlibrary = OpenLibraryClient(client)
        for index, target in enumerate(pending, 1):
            key = target.isbn13 or target.isbn_raw
            try:
                outcome = await discover_one(target, client, google, budget, openlibrary)
            except Exception as exc:  # noqa: BLE001 - one bad row must not stop the batch
                outcome = Outcome(
                    isbn=key, title=target.title, author=target.author,
                    publisher=target.publisher, status=ERROR,
                    notes=f"{type(exc).__name__}: {exc}",
                    book_ids=target.book_ids,
                )
            # Quota-blocked rows are deliberately NOT cached: they were never
            # actually checked, so a later run must retry them.
            if outcome.status != QUOTA_BLOCKED:
                cache[key] = asdict(outcome)
            else:
                blocked_now += 1
            if args.verbose and index % 10 == 0:
                print(f"  {index}/{len(pending)} … {outcome.status}")
                save_cache(cache)  # progress after each batch chunk

    save_cache(cache)
    print(f"google calls used: {budget.used}")

    outcomes = [Outcome(**cache[t.isbn13 or t.isbn_raw]) for t in targets
                if (t.isbn13 or t.isbn_raw) in cache]

    # Books that were never checked (quota spent before reaching them) must be
    # reported separately — they are NOT known to be sourceless.
    for t in targets:
        key = t.isbn13 or t.isbn_raw
        if key not in cache:
            outcomes.append(
                Outcome(
                    isbn=key, title=t.title, author=t.author,
                    publisher=t.publisher, status=QUOTA_BLOCKED,
                    notes="not checked: Google Books daily quota exhausted",
                    book_ids=t.book_ids,
                )
            )

    paths = write_reports(outcomes, len(targets))
    print(f"\nprocessed: {len(outcomes)} / {len(targets)}")
    for name, path in paths.items():
        print(f"written [{name}]: {path}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", required=True)
    parser.add_argument("--limit", type=int, default=0, help="only N this run")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main_async(args)))


if __name__ == "__main__":
    main()


