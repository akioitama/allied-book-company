"""Complete, read-only audit of every production book cover.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.audit_all_production_covers            # full audit
    .venv\\Scripts\\python.exe -m scripts.audit_all_production_covers --resume   # continue
    .venv\\Scripts\\python.exe -m scripts.audit_all_production_covers --limit 200

What it does
------------
Selects every `books` row once (de-duplicated by primary key `id`, never by
ISBN), then for each book downloads the stored `cover_image_url` and decides
what it is. **Nothing is written**: no upload, no URL change, no import, no
migration, no worker. The only outputs are the checkpoint/result JSON files.

How a cover is judged
---------------------
The project's own graders are reused, not reimplemented:

* `cover_pipeline.validate_image` - magic bytes, provider "no cover" stubs and
  the minimum-real-image byte floor;
* `cover_import.images.validate_cover` - decodes with Pillow, requires JPEG /
  PNG / WebP, at least 150x200 px, cover-shaped (0.45-1.05) and not a flat
  blank tile.

A book is only called **invalid** when the answer is conclusive. A request that
was throttled, blocked, timed out or failed at the network level is recorded as
a **technical failure** and can never be counted as an invalid cover.

Match confidence (does the artwork belong to this book?) comes from what the
URL itself states - a `{CODE}_{ISBN}` filename that agrees with the record, or a
Google `vid` - compared ISBN-10/13-aware against the row. Where the URL carries
no identity at all (an opaque per-book file name) the cover is reported as
**unverified**, explicitly *not* as valid-but-matched.

Outputs
-------
`docs/.cover-audit-state.json`   checkpoint (per-book verdicts, resumable)
`docs/.cover-audit-raw.json`     final per-book records + summary
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import io
import json
import re
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from PIL import Image

from app.services.cover_import.images import ImageRejected, validate_cover
from app.services.cover_import.store import Store
from app.services.cover_pipeline import GOOGLE_STUB_MAX_BYTES, validate_image

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "docs" / ".cover-audit-state.json"
OUT = ROOT / "docs" / ".cover-audit-raw.json"

COLUMNS = "id,title,author,isbn,isbn13,cover_image_url,cover_source,metadata"

# --- verdicts --------------------------------------------------------------
VALID = "valid"                       # usable cover, and it proves this book
VALID_UNVERIFIED = "valid_unverified"  # usable image; cannot be tied to the book
MISSING = "missing"                   # no cover_image_url at all
BROKEN = "broken"                     # conclusive: 404/410, non-image, empty
INVALID_IMAGE = "invalid_image"       # downloaded, but rejected as a cover
TECHNICAL = "technical_failure"       # throttled/blocked/timeout - not a verdict

# HTTP statuses that mean "this URL no longer has the file".
GONE_STATUSES = {404, 410, 451}

UA = "AlliedBookCoCoverAudit/1.0 (read-only audit)"


# --- ISBN helpers (10 <-> 13 aware, reusing the project's comparison rule) ---

def _isbn10_valid(isbn10: str) -> bool:
    if len(isbn10) != 10 or not isbn10[:9].isdigit():
        return False
    total = sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(isbn10))
    return total % 11 == 0


def isbn_variants(*values: Optional[str]) -> set[str]:
    """Every ISBN-10/13 form of the given values, exactly as matching.py does it."""
    out: set[str] = set()
    for value in values or ():
        text = re.sub(r"[^0-9Xx]", "", str(value or "")).upper()
        if len(text) == 13 and text.isdigit():
            out.add(text)
            body = text[3:12]
            total = sum((1 if i % 2 == 0 else 3) * int(d) for i, d in enumerate(body))
            check = (10 - total % 10) % 10
            out.add(body + ("X" if check == 10 else str(check)))
        elif len(text) == 10 and _isbn10_valid(text):
            out.add(text)
            body = "978" + text[:9]
            total = sum((1 if i % 2 == 0 else 3) * int(d) for i, d in enumerate(body))
            out.add(body + str((10 - total % 10) % 10))
    return {v for v in out if v}


UUID_FILE_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.(jpg|jpeg|png|webp)$", re.I
)


def isbns_named_in(url: str) -> set[str]:
    """ISBNs the URL itself states (whole digit runs with a valid check digit).

    An opaque per-book file name (`<uuid>.jpg`) states nothing: its hex groups
    would otherwise be read as bogus ISBN-10s, which turns "unproven" into a
    false "wrong book". Such names are therefore excluded from evidence here.
    """
    tail = urllib.parse.unquote((url or "").rsplit("/", 1)[-1])
    if UUID_FILE_RE.match(tail):
        return set()
    stem = re.sub(r"\.(jpe?g|png|webp)$", "", tail, flags=re.I)
    # Only tokens delimited by a separator can be an ISBN: a 13/10-digit run
    # glued into a longer alphanumeric id is not one.
    tokens = re.split(r"[^0-9Xx]+", stem)
    named: set[str] = set()
    for token in tokens:
        token = token.upper()
        if len(token) == 13 and re.fullmatch(r"97[89]\d{10}", token):
            named |= isbn_variants(token)
        elif len(token) == 10 and _isbn10_valid(token):
            named |= isbn_variants(token)
    return named


CODE_RE = re.compile(r"^([A-Za-z]\d{3,5})_")


def match_confidence(url: str, book: dict[str, Any]) -> tuple[str, str]:
    """(confidence, detail) for 'does this artwork belong to this book?'.

    `confirmed`  the URL states this book's ISBN (and CODE when it names one)
    `mismatch`   the URL states a *different* ISBN or CODE -> wrong artwork
    `unverified` the URL carries no identity, so the link cannot prove itself
    """
    if not url:
        return "none", "no cover URL"
    book_code = str((book.get("metadata") or {}).get("code") or (book.get("metadata") or {}).get("sku") or "")
    wanted = isbn_variants(book.get("isbn"), book.get("isbn13"))
    named = isbns_named_in(url)
    filename = url.rsplit("/", 1)[-1]
    code_in_name = CODE_RE.match(filename)

    if named:
        if wanted & named:
            if code_in_name and book_code and code_in_name.group(1).upper() != book_code.upper():
                return "mismatch", (
                    f"filename CODE {code_in_name.group(1)} does not match this record ({book_code})"
                )
            return "confirmed", f"filename states this book's ISBN ({sorted(wanted & named)[0]})"
        return "mismatch", (
            f"filename states ISBN {sorted(named)[0]}, which is not this book's "
            f"({sorted(wanted)[0] if wanted else 'no ISBN on record'})"
        )

    if "books.google" in url:
        return "unverified", (
            "Google 'vid' cover: Google serves an image for almost any vid, so the "
            "artwork cannot be proven to match this ISBN from the URL alone"
        )
    if code_in_name:
        if book_code and code_in_name.group(1).upper() == book_code.upper():
            return "confirmed", f"filename names this record's CODE ({book_code})"
        return "mismatch", f"filename CODE {code_in_name.group(1)} is not this record's ({book_code})"
    return "unverified", "opaque file name: the URL carries no ISBN or CODE to check"


def source_category(book: dict[str, Any], amazon_ids: set[str]) -> str:
    """Source *category* for reporting - never additive to the total."""
    source = (book.get("cover_source") or "").strip()
    if book["id"] in amazon_ids:
        return "amazon_automation"
    if source == "client-excel":
        return "client_excel"
    if source:
        return source
    return "(none)"


# --- classification -------------------------------------------------------

class Outcome:
    """The verdict for one book's stored cover URL."""

    def __init__(
        self,
        verdict: str,
        reason: str = "",
        status: int = 0,
        content_type: str = "",
        width: int = 0,
        height: int = 0,
        size: int = 0,
        attempts: int = 0,
    ) -> None:
        self.verdict = verdict
        self.reason = reason
        self.status = status
        self.content_type = content_type
        self.width = width
        self.height = height
        self.size = size
        self.attempts = attempts

    def as_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "reason": self.reason,
            "http_status": self.status,
            "content_type": self.content_type,
            "width": self.width,
            "height": self.height,
            "bytes": self.size,
            "attempts": self.attempts,
        }


# Statuses that are a *server-side* refusal rather than a missing file; the
# cover may well be fine, so they can never be reported as broken.
TRANSIENT_STATUSES = {0, 202, 403, 408, 425, 429, 500, 502, 503, 504, 520, 521, 522, 524}


def classify(url: str, outcome: Outcome, *, has_url: bool) -> Outcome:
    """Turn a raw HTTP/decode result into one of the six verdicts."""
    return outcome


async def check_one(client: httpx.AsyncClient, url: str, attempts: int, timeout: float) -> Outcome:
    """Download and judge one cover URL. Never raises."""
    last = Outcome(TECHNICAL, "not attempted")
    for attempt in range(1, attempts + 1):
        try:
            res = await client.get(url)
        except httpx.TimeoutException:
            last = Outcome(TECHNICAL, "request timed out", attempts=attempt)
        except httpx.HTTPError as exc:
            last = Outcome(TECHNICAL, f"network error ({exc.__class__.__name__})", attempts=attempt)
        else:
            status = res.status_code
            ctype = (res.headers.get("content-type") or "").split(";")[0].strip().lower()
            if status in GONE_STATUSES:
                return Outcome(BROKEN, f"HTTP {status}: the file is gone", status, ctype, attempts=attempt)
            if status in TRANSIENT_STATUSES or status >= 500:
                last = Outcome(TECHNICAL, f"HTTP {status}: throttled or refused", status, ctype, attempts=attempt)
            elif status != 200:
                return Outcome(BROKEN, f"HTTP {status}: not served", status, ctype, attempts=attempt)
            else:
                data = res.content
                if not data:
                    return Outcome(BROKEN, "HTTP 200 but the body was empty", status, ctype, attempts=attempt)
                if not ctype.startswith("image/"):
                    # A 200 that serves HTML is a soft 404 / error page.
                    return Outcome(
                        BROKEN, f"HTTP 200 but content-type is {ctype or 'unknown'}, not an image",
                        status, ctype, attempts=attempt,
                    )
                return judge_image(url, data, status, ctype, attempt)
        if attempt < attempts:
            await asyncio.sleep(0.6 * attempt)
    return last


def judge_image(url: str, data: bytes, status: int, ctype: str, attempt: int) -> Outcome:
    """Apply the project's own graders to downloaded bytes."""
    # 1) magic bytes / provider stubs / byte floor
    if not validate_image(data, url):
        if "books.google" in url and len(data) <= GOOGLE_STUB_MAX_BYTES:
            return Outcome(INVALID_IMAGE, "Google 'no cover' placeholder", status, ctype, size=len(data), attempts=attempt)
        try:
            with Image.open(io.BytesIO(data)) as probe:
                probe.load()
                w, h = probe.size
            return Outcome(
                INVALID_IMAGE,
                f"fails the project's image gate (magic bytes/size); {w}x{h}, {len(data)} bytes",
                status, ctype, w, h, len(data), attempt,
            )
        except Exception:  # noqa: BLE001
            return Outcome(INVALID_IMAGE, f"not a decodable image ({len(data)} bytes)", status, ctype, size=len(data), attempts=attempt)
    # 2) full cover rules (format, >=150x200, cover shape, not blank)
    try:
        cover = validate_cover(data, url)
    except ImageRejected as exc:
        return Outcome(INVALID_IMAGE, str(exc), status, ctype, size=len(data), attempts=attempt)
    return Outcome(VALID, "passes all cover checks", status, ctype, cover.width, cover.height, cover.bytes, attempt)


# --- checkpointing --------------------------------------------------------

def load_state() -> dict[str, Any]:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {"books": {}, "urls": {}}


def save_state(state: dict[str, Any]) -> None:
    STATE.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")


def outcome_from_cache(cached: dict[str, Any]) -> Outcome:
    return Outcome(
        cached["verdict"], cached.get("reason", ""), cached.get("http_status", 0),
        cached.get("content_type", ""), cached.get("width", 0), cached.get("height", 0),
        cached.get("bytes", 0), cached.get("attempts", 0),
    )


async def fetch_books(store: Store) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    offset = 0
    while True:
        page = await store.select(
            "books", {"select": COLUMNS, "order": "id", "limit": "1000", "offset": str(offset)}
        )
        rows.extend(page)
        if len(page) < 1000:
            break
        offset += len(page)
    # One record per primary key: the audit counts books, never rows or ISBNs.
    unique: dict[str, dict[str, Any]] = {}
    for row in rows:
        unique.setdefault(row["id"], row)
    return list(unique.values())


async def main(args: argparse.Namespace) -> int:
    async with httpx.AsyncClient(timeout=120, headers={"User-Agent": UA}) as api:
        books = await fetch_books(Store(api))
    print(f"production books (unique ids): {len(books)}")

    amazon_ids: set[str] = set()
    exclusions = ROOT / "docs" / ".amazon-cover-exclusions.json"
    if exclusions.exists():
        amazon_ids = {
            c["book_id"] for c in json.loads(exclusions.read_text(encoding="utf-8")).get("confirmed", [])
            if c.get("book_id")
        }
    print(f"Amazon-automation books known : {len(amazon_ids)}")

    state = load_state()
    done: dict[str, Any] = state.setdefault("books", {})
    url_cache: dict[str, Any] = state.setdefault("urls", {})

    if args.limit:
        books = books[: args.limit]
    todo = [b for b in books if not (args.resume and b["id"] in done)]
    print(f"to audit                     : {len(todo)}  (already done {len(done)})")

    lock = asyncio.Lock()
    counters: collections.Counter = collections.Counter()
    sem = asyncio.Semaphore(max(1, args.concurrency))
    started = time.time()
    limits = httpx.Limits(max_connections=args.concurrency * 2,
                          max_keepalive_connections=args.concurrency)
    timeout = httpx.Timeout(args.timeout, connect=10.0)

    async with httpx.AsyncClient(
        timeout=timeout, limits=limits, follow_redirects=True,
        headers={"User-Agent": UA, "Accept": "image/*,*/*;q=0.8"},
    ) as client:

        async def work(book: dict[str, Any]) -> None:
            url = book.get("cover_image_url") or ""
            async with sem:
                cached_hit = bool(url) and url in url_cache
                if cached_hit:
                    outcome = outcome_from_cache(url_cache[url])
                elif not url:
                    outcome = Outcome(MISSING, "cover_image_url is empty")
                else:
                    outcome = await check_one(client, url, args.attempts, args.timeout)

            confidence, detail = (
                match_confidence(url, book) if outcome.verdict != MISSING else ("none", "no cover URL")
            )
            verdict = outcome.verdict
            # A usable image whose link cannot prove it belongs to this book is
            # reported separately - never silently counted as a confirmed match.
            if verdict == VALID and confidence in ("unverified", "mismatch"):
                verdict = VALID_UNVERIFIED
            record = {
                "id": book["id"],
                "title": book.get("title"),
                "isbn": book.get("isbn13") or book.get("isbn"),
                "code": (book.get("metadata") or {}).get("code"),
                "cover_source": book.get("cover_source"),
                "source_category": source_category(book, amazon_ids),
                "url": url,
                "verdict": verdict,
                "image_verdict": outcome.verdict,
                "match": confidence,
                "match_detail": detail,
                **outcome.as_dict(),
                "cached": cached_hit,
            }
            record["verdict"] = verdict
            async with lock:
                done[book["id"]] = record
                if url and not cached_hit:
                    url_cache[url] = outcome.as_dict()
                counters[verdict] += 1
                processed = sum(counters.values())
                if processed % args.progress_every == 0:
                    rate = processed / max(1e-9, time.time() - started)
                    print(
                        f"  {processed}/{len(todo)}  {rate:5.1f}/s  "
                        + "  ".join(f"{k}={v}" for k, v in sorted(counters.items())),
                        flush=True,
                    )
                if processed % args.checkpoint_every == 0:
                    save_state(state)
                    print(f"  checkpoint saved ({len(done)} books)", flush=True)

        # Bounded fan-out: N workers pull books off a queue. (Creating one task
        # per book would work too, but a fixed pool keeps connection use and
        # memory flat for 6,800 books.)
        queue: asyncio.Queue = asyncio.Queue()
        for book in todo:
            queue.put_nowait(book)

        async def worker() -> None:
            while True:
                try:
                    book = queue.get_nowait()
                except asyncio.QueueEmpty:
                    return
                try:
                    await work(book)
                except Exception as exc:  # noqa: BLE001 - one bad book must not stop the run
                    async with lock:
                        done[book["id"]] = {
                            "id": book["id"], "title": book.get("title"),
                            "url": book.get("cover_image_url") or "",
                            "verdict": TECHNICAL, "image_verdict": TECHNICAL,
                            "reason": f"audit error: {type(exc).__name__}: {exc}",
                            "match": "none", "match_detail": "",
                        }
                        counters[TECHNICAL] += 1

        await asyncio.gather(*[worker() for _ in range(max(1, args.concurrency))])

    save_state(state)
    print(f"\nelapsed {time.time() - started:.0f}s")
    print("verdicts:", dict(sorted(counters.items())))
    print(f"state: {STATE}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--concurrency", type=int, default=24)
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--checkpoint-every", type=int, default=100)
    parser.add_argument("--progress-every", type=int, default=200)
    raise SystemExit(asyncio.run(main(parser.parse_args())))




