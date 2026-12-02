"""Read-only audit: how many catalogue books have a cover available online?

    cd backend
    .venv\\Scripts\\python.exe -m scripts.audit_cover_availability --out ..\\docs\\cover-audit.json

What it does (and does not do):

* READ-ONLY. It selects `books` rows and GETs image URLs. It never updates
  `books`, never uploads to storage, never starts a job or a worker, and writes
  nothing except the JSON file you name with `--out`.
* It reuses the project's own machinery: `cover_pipeline.validate_image`
  (magic bytes / provider stubs / minimum size), the strict ISBN gate
  (`strict_verify_from_row`) for every source-derived candidate, and the
  resolver's source order (Google static URL -> Google Books API by ISBN ->
  Open Library by ISBN).
* Google quota: every Google *API* call is counted against
  `GOOGLE_BOOKS_DAILY_LIMIT` and the audit stops asking Google once that budget
  is spent. Google's static cover CDN is not an API call and costs no quota.
* Images are downloaded into memory only, to answer "is there a real cover
  here?" — nothing is written to disk.

Statuses reported per book
    ok                 a validated cover is stored in cover_image_url
    broken             a cover URL is stored but 404s / is not a usable image
    available_online   nothing usable stored, but a verified cover exists online
    none               every source answered and none has a cover for this ISBN
    unchecked          a source could not be reached (network, quota, timeout,
                       missing ISBN) — the book is NOT known to be coverless
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import sys
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from PIL import Image

from app.core.config import settings
from app.services.cover_pipeline import GOOGLE_STUB_MAX_BYTES, validate_image
from app.services.cover_import.google_books import GoogleBooksClient, GoogleBooksUnavailable
from app.services.cover_import.matching import title_similarity
from app.services.cover_import.openlibrary import OpenLibraryClient, OpenLibraryUnavailable
from app.services.cover_import.sources import book_from_live
from app.services.cover_import.strict import listing_from_volume, strict_verify_from_row

OK = "ok"
BROKEN = "broken"
AVAILABLE_ONLINE = "available_online"
NONE = "none"
UNCHECKED = "unchecked"

GOOGLE_MIN_INTERVAL = 1.0       # the spacing the real client uses
MIN_TITLE_SIMILARITY = 0.55     # the resolver's own threshold


@dataclass
class BookAudit:
    isbn: str
    title: str
    author: str
    stored_url: str = ""
    stored_detail: str = ""
    stored_status: str = ""          # ok | broken | error | empty
    online_source: str = ""
    online_url: str = ""
    online_detail: str = ""
    sources_tried: list[str] = field(default_factory=list)
    sources_unavailable: list[str] = field(default_factory=list)
    status: str = UNCHECKED
    notes: str = ""


class ImageInspector:
    """Decide whether an image URL really serves a cover (in memory only)."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def check(self, url: str) -> tuple[bool, str, dict[str, Any]]:
        """Return (is_real_cover, reason, info). Transport failures raise."""
        res = await self._client.get(url, follow_redirects=True)
        if res.status_code == 404:
            return False, "HTTP 404", {"status": 404}
        if res.status_code != 200:
            return False, f"HTTP {res.status_code}", {"status": res.status_code}
        data = res.content
        info: dict[str, Any] = {"status": 200, "bytes": len(data)}
        if "books.google" in url and len(data) <= GOOGLE_STUB_MAX_BYTES:
            return False, "provider placeholder (Google 'no cover' stub)", info
        content_type = validate_image(data, url)
        if not content_type:
            return False, "not a usable image (placeholder / too small / bad format)", info
        try:
            with Image.open(io.BytesIO(data)) as img:
                img.load()
                width, height = img.size
        except Exception as exc:  # noqa: BLE001 - any decode failure is a reject
            return False, f"image did not decode ({exc.__class__.__name__})", info
        info.update({"width": width, "height": height, "content_type": content_type})
        if width < 60 or height < 60:
            return False, f"image too small ({width}x{height})", info
        aspect = width / height if height else 0
        if not (0.4 <= aspect <= 1.1):
            return False, f"not cover-shaped ({width}x{height}, ratio {aspect:.2f})", info
        return True, f"{width}x{height} {content_type}", info


class GoogleBudget:
    """Hard stop so the audit can never eat the daily Google quota."""

    def __init__(self) -> None:
        self.limit = int(settings.google_books_daily_limit)
        self.used = 0
        self.last_call = 0.0
        self.exhausted = False

    async def acquire(self) -> None:
        if self.exhausted or self.used >= self.limit:
            self.exhausted = True
            raise GoogleBooksUnavailable(
                f"audit stopped at the configured budget ({self.limit} Google API calls)"
            )
        wait = GOOGLE_MIN_INTERVAL - (time.time() - self.last_call)
        if wait > 0:
            await asyncio.sleep(wait)
        self.used += 1
        self.last_call = time.time()


async def audit_book(
    row: dict[str, Any],
    inspector: ImageInspector,
    google: GoogleBooksClient,
    budget: GoogleBudget,
    openlibrary: Optional[OpenLibraryClient],
    check_online: bool,
) -> BookAudit:
    isbn = str(row.get("isbn") or "").strip()
    record = BookAudit(
        isbn=isbn,
        title=str(row.get("title") or ""),
        author=str(row.get("author") or ""),
        stored_url=str(row.get("cover_image_url") or "").strip(),
    )

    # 1) The cover we already store ---------------------------------------
    if record.stored_url:
        try:
            ok, reason, _ = await inspector.check(record.stored_url)
            record.stored_status = OK if ok else BROKEN
            record.stored_detail = reason
        except httpx.HTTPError as exc:
            record.stored_status = "error"
            record.stored_detail = f"network error: {exc.__class__.__name__}"
            record.sources_unavailable.append("stored-url")
    else:
        record.stored_status = "empty"
        record.stored_detail = "no cover_image_url"

    if record.stored_status == OK:
        record.status = OK
        return record

    if not check_online:
        record.status = UNCHECKED
        record.notes = "online discovery skipped (--no-online)"
        return record

    if not isbn:
        record.status = UNCHECKED
        record.notes = "no ISBN: the source chain is ISBN-only, so nothing could be asked"
        return record

    # 2) Is a usable cover available online? ------------------------------
    # Google's static `books/content?vid=ISBN…` CDN is deliberately NOT used to
    # answer this question: it answers HTTP 200 with *some* book cover even for
    # ISBNs that do not exist (verified with a made-up ISBN, which returned an
    # unrelated real cover). It cannot prove that a cover exists for THIS book,
    # so only sources that state an ISBN are consulted.

    # 2a) Google Books API by ISBN — budgeted, and gated on the strict check.
    record.sources_tried.append("google-api")
    volumes: list[Any] = []
    try:
        await budget.acquire()
        volumes = await google.by_isbn(isbn)
    except GoogleBooksUnavailable as exc:
        record.sources_unavailable.append(f"google-api: {exc}")

    for volume in volumes:
        if isbn not in {volume.isbn13, volume.isbn10}:
            continue
        similarity = title_similarity(
            record.title, volume.manuscript_title or volume.title
        )
        if similarity < MIN_TITLE_SIMILARITY:
            continue
        if not strict_verify_from_row(row, listing_from_volume(volume)).verified:
            continue
        for url in volume.image_candidates():
            try:
                ok, reason, _ = await inspector.check(url)
            except httpx.HTTPError as exc:
                record.sources_unavailable.append(f"google-api image: {exc.__class__.__name__}")
                continue
            if ok:
                record.status = AVAILABLE_ONLINE
                record.online_source = "google-api"
                record.online_url = url
                record.online_detail = f"title similarity {similarity:.0%}; {reason}"
                record.notes = f"Google volume {volume.volume_id}"
                return record

    # 2b) Open Library by ISBN — optional third source, paced.
    if openlibrary is not None:
        record.sources_tried.append("openlibrary")
        try:
            edition = await openlibrary.by_isbn(isbn)
        except OpenLibraryUnavailable as exc:
            record.sources_unavailable.append(f"openlibrary: {exc}")
            edition = None
        if edition is not None:
            candidates = edition.image_candidates()
            for url in candidates:
                try:
                    ok, reason, _ = await inspector.check(url)
                except httpx.HTTPError as exc:
                    record.sources_unavailable.append(
                        f"openlibrary image: {exc.__class__.__name__}"
                    )
                    continue
                if ok:
                    record.status = AVAILABLE_ONLINE
                    record.online_source = "openlibrary"
                    record.online_url = url
                    record.online_detail = reason
                    return record
            note = (
                f"openlibrary: {len(candidates)} cover id(s), none usable"
                if candidates
                else "openlibrary: edition has no cover id"
            )
            record.online_detail = (
                f"{record.online_detail} | {note}" if record.online_detail else note
            )

    # 3) Verdict ----------------------------------------------------------
    if record.sources_unavailable:
        # A source was never really consulted, so "no cover" cannot be claimed.
        record.status = UNCHECKED
        record.notes = "; ".join(record.sources_unavailable)[:300]
    else:
        record.status = NONE
    return record


BOOK_COLUMNS = (
    "id, title, author, isbn, cover_image_url, cover_source, price_cents, "
    "discount_percent, stock, format, publish_year, published_at, metadata"
)


def fetch_books() -> list[dict[str, Any]]:
    """READ-ONLY: every book row, paged, with the fields the audit needs."""
    from supabase import create_client

    client = create_client(settings.supabase_url, settings.supabase_service_role_key)
    rows: list[dict[str, Any]] = []
    page, size = 0, 1000
    while True:
        res = (
            client.table("books")
            .select(BOOK_COLUMNS)
            .order("title")
            .range(page * size, page * size + size - 1)
            .execute()
        )
        batch = res.data or []
        rows.extend(batch)
        if len(batch) < size:
            break
        page += 1
    return rows


def summarise(records: list[BookAudit]) -> dict[str, Any]:
    counts = Counter(r.status for r in records)
    stored = Counter(r.stored_status for r in records)
    total = len(records)
    return {
        "total_books": total,
        "valid_cover_stored": counts[OK],
        "cover_available_online_not_stored": counts[AVAILABLE_ONLINE],
        "no_cover_found_online": counts[NONE],
        "broken_or_invalid_stored_url": stored[BROKEN],
        "stored_url_network_error": stored["error"],
        "unchecked_due_to_errors": counts[UNCHECKED],
        "books_without_isbn": sum(1 for r in records if not r.isbn),
        "pct_no_available_cover": round(100.0 * counts[NONE] / total, 2) if total else 0.0,
        "pct_no_available_cover_upper_bound": round(
            100.0 * (counts[NONE] + counts[UNCHECKED]) / total, 2
        ) if total else 0.0,
        "stored_url_status": dict(stored),
    }


async def main_async(args: argparse.Namespace) -> int:
    print(f"Supabase configured:  {bool(settings.supabase_url)}")
    print(f"Google key configured:{bool(settings.google_books_api_key)}")
    print(f"Google daily limit:   {settings.google_books_daily_limit}")
    print(f"Open Library enabled: {settings.cover_fallback_openlibrary_enabled}")

    rows = fetch_books()
    print(f"books read: {len(rows)}")
    if args.limit:
        rows = rows[: args.limit]
        print(f"limited to {len(rows)} books")

    budget = GoogleBudget()
    headers = {"User-Agent": "AlliedBookCoCoverAudit/1.0 (read-only audit)"}
    timeout = httpx.Timeout(20.0, connect=8.0)
    async with httpx.AsyncClient(timeout=timeout, headers=headers) as http:
        inspector = ImageInspector(http)
        google = GoogleBooksClient(http)
        openlibrary = (
            OpenLibraryClient(http)
            if settings.cover_fallback_openlibrary_enabled
            else None
        )

        records: list[BookAudit] = []
        for index, row in enumerate(rows, 1):
            try:
                record = await audit_book(
                    row, inspector, google, budget, openlibrary, not args.no_online
                )
            except Exception as exc:  # noqa: BLE001 - one bad row must not stop the audit
                record = BookAudit(
                    isbn=str(row.get("isbn") or ""),
                    title=str(row.get("title") or ""),
                    author=str(row.get("author") or ""),
                    status=UNCHECKED,
                    notes=f"audit error: {type(exc).__name__}: {exc}",
                )
            records.append(record)
            if args.verbose and index % 25 == 0:
                print(f"  {index}/{len(rows)} … {record.status}")

    summary = summarise(records)
    summary["google_api_calls_used"] = budget.used
    summary["google_budget_exhausted"] = budget.exhausted
    payload = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "read_only": True,
        "summary": summary,
        "books": [asdict(r) for r in records],
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print(f"written: {out}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="cover-audit.json", help="JSON result path")
    parser.add_argument("--limit", type=int, default=0, help="only audit the first N books")
    parser.add_argument("--no-online", action="store_true", help="only check stored URLs")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main_async(args)))


if __name__ == "__main__":
    main()
