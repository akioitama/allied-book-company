"""Google Books API — ISBN lookup used as the first fallback after Amazon.

Only `isbn:` queries are issued, and only volumes whose `industryIdentifiers`
contain our ISBN are considered. A volume without our ISBN is never a match,
however similar its title looks.

Terms and limits (checked 2026-11-28):
* every request must identify the application with an API key
  (`GOOGLE_BOOKS_API_KEY`); unkeyed calls are capped at a tiny daily "Queries"
  quota and answer HTTP 429 — that is what happens without a key;
* requests are serialised and spaced, 429/5xx back off, and a 429 starts a
  cool-down so a bulk run cannot spin on the quota;
* the response is trimmed with `fields=` to metadata plus image links.

Cover images come from Google's `imageLinks`; they are downloaded, validated and
re-uploaded into our own `book-covers` bucket exactly like an Amazon cover, so
the site never hot-links Google.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx

from app.core.config import settings
from app.services.cover_import.text import digits
from app.services.cover_import.validate import isbn10_from_isbn13, isbn13_from_isbn10

logger = logging.getLogger(__name__)

VOLUMES_URL = "https://www.googleapis.com/books/v1/volumes"
_FIELDS = (
    "totalItems,items(id,volumeInfo(title,authors,publisher,publishedDate,"
    "industryIdentifiers,pageCount,categories,language,imageLinks))"
)
_MIN_INTERVAL = 1.0        # one request per second
_COOLDOWN_SECONDS = 300.0  # after a 429, rest for five minutes
_TIMEOUT = 20.0


class GoogleBooksUnavailable(RuntimeError):
    """Key missing, quota exhausted or transport failure."""


async def _call(hook: Optional[Any], *args: Any) -> None:
    """Invoke an optional sync/async hook."""
    if hook is None:
        return
    result = hook(*args)
    if hasattr(result, "__await__"):
        await result


def _backoff(attempt: int) -> float:
    """Exponential backoff with a hard ceiling (seconds)."""
    base = max(0.1, float(settings.google_books_backoff_base))
    ceiling = max(base, float(settings.google_books_backoff_max))
    return min(ceiling, base ** max(1, attempt))


@dataclass
class GoogleVolume:
    volume_id: str
    title: str = ""
    subtitle: str = ""
    authors: list[str] = field(default_factory=list)
    publisher: str = ""
    published_date: str = ""
    isbn13: str = ""
    isbn10: str = ""
    page_count: Optional[int] = None
    language: str = ""
    image_links: dict[str, str] = field(default_factory=dict)

    @property
    def author_text(self) -> str:
        return ", ".join(self.authors)

    @property
    def manuscript_title(self) -> str:
        """Main title plus its subtitle when Google publishes them separately."""
        if self.subtitle and self.subtitle.lower() not in self.title.lower():
            return f"{self.title}: {self.subtitle}"
        return self.title

    def image_candidates(self) -> list[str]:
        """Largest rendition first.

        Google's `imageLinks` are small thumbnails; `fife=w1200` asks its CDN for
        the biggest rendition it has. Any sizing parameter already present is
        replaced, so the URL never carries `zoom=1&zoom=1`.
        """
        base = ""
        for key in ("large", "medium", "small", "thumbnail", "smallThumbnail"):
            if self.image_links.get(key):
                base = self.image_links[key]
                break
        base = (base or "").replace("http://", "https://")
        if not base:
            return []
        if "books.google." not in base:
            return [base]
        import re

        stripped = re.sub(r"[?&](zoom|fife)=[^&]*", "", base)
        joiner = "&" if "?" in stripped else "?"
        return [f"{stripped}{joiner}zoom=1&fife=w1200", base]

class GoogleBooksClient:
    """Serialised, keyed Google Books lookups (one instance per process)."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        self._last_call = 0.0
        self._cooldown_until = 0.0
        self.quota_exhausted = False

    @property
    def configured(self) -> bool:
        return bool(settings.google_books_api_key)

    def cool_down_remaining(self) -> int:
        return max(0, int(self._cooldown_until - time.time()))

    async def by_isbn(
        self,
        isbn: str,
        *,
        on_request: Optional[Any] = None,
        check_budget: Optional[Any] = None,
        on_cooldown: Optional[Any] = None,
    ) -> list[GoogleVolume]:
        """Volumes Google returns for `isbn:` (an empty list means none).

        Retry policy (approved D2):
          * 5xx and transient network errors are retried with exponential
            backoff, at most `GOOGLE_BOOKS_MAX_ATTEMPTS` attempts in total;
          * **429 is never retried** — it starts a cool-down and returns
            unavailable, so the row is not burned;
          * other 4xx are permanent and fail immediately without retrying;
          * exhaustion raises `GoogleBooksUnavailable`, never "no results".

        Hooks (all optional, awaited when they are coroutines):
          `check_budget()` raises `GoogleBooksUnavailable` when the daily budget
          is spent — checked before **every** attempt, so retries cannot
          overspend; `on_request(n)` records one outgoing request (retries
          included) in the durable counter; `on_cooldown(seconds)` persists the
          cool-down so a restarted worker honours it.
        """
        if not settings.cover_fallback_google_enabled:
            raise GoogleBooksUnavailable("Google Books fallback is disabled")
        if not self.configured:
            raise GoogleBooksUnavailable(
                "GOOGLE_BOOKS_API_KEY is not configured (unkeyed calls hit the daily quota)"
            )

        attempts = max(1, int(settings.google_books_max_attempts))
        last_error = "no attempt made"

        for attempt in range(1, attempts + 1):
            await _call(check_budget)

            now = time.time()
            if now < self._cooldown_until:
                raise GoogleBooksUnavailable(
                    f"Google Books quota cool-down ({self.cool_down_remaining()}s left)"
                )
            wait = _MIN_INTERVAL - (now - self._last_call)
            if wait > 0:
                await asyncio.sleep(wait)

            await _call(on_request, 1)
            try:
                res = await self._client.get(
                    VOLUMES_URL,
                    params={
                        "q": f"isbn:{isbn}",
                        "country": "US",
                        "fields": _FIELDS,
                        "key": settings.google_books_api_key,
                    },
                    timeout=_TIMEOUT,
                )
            except httpx.HTTPError as exc:
                # Transient (timeout, connection reset) -> retry with backoff.
                last_error = f"Google Books request failed: {exc.__class__.__name__}"
                if attempt < attempts:
                    await asyncio.sleep(_backoff(attempt))
                    continue
                raise GoogleBooksUnavailable(last_error) from exc
            finally:
                self._last_call = time.time()

            if res.status_code == 429:
                # Quota / rate limit: never retried, cooled down instead.
                self._cooldown_until = time.time() + _COOLDOWN_SECONDS
                self.quota_exhausted = True
                await _call(on_cooldown, _COOLDOWN_SECONDS)
                raise GoogleBooksUnavailable("Google Books quota exceeded (HTTP 429)")

            if res.status_code >= 500:
                last_error = f"Google Books error HTTP {res.status_code}"
                if attempt < attempts:
                    await asyncio.sleep(_backoff(attempt))
                    continue
                raise GoogleBooksUnavailable(last_error)

            if res.status_code != 200:
                # Permanent client error: no retry.
                raise GoogleBooksUnavailable(
                    f"Google Books HTTP {res.status_code}: {res.text[:160]}"
                )

            payload = res.json() or {}
            volumes = [self._to_volume(item) for item in (payload.get("items") or [])]
            return [v for v in volumes if v is not None]

        raise GoogleBooksUnavailable(last_error)

    @staticmethod
    def _to_volume(item: dict[str, Any]) -> Optional[GoogleVolume]:
        info = item.get("volumeInfo") or {}
        isbn13 = isbn10 = ""
        for ident in info.get("industryIdentifiers") or []:
            kind = (ident.get("type") or "").upper()
            value = digits(ident.get("identifier") or "")
            if kind == "ISBN_13" and not isbn13:
                isbn13 = value
            elif kind == "ISBN_10" and not isbn10:
                isbn10 = value
        if not isbn13 and isbn10:
            isbn13 = isbn13_from_isbn10(isbn10) or ""
        if not isbn10 and isbn13:
            isbn10 = isbn10_from_isbn13(isbn13) or ""
        return GoogleVolume(
            volume_id=item.get("id") or "",
            title=(info.get("title") or "").strip(),
            subtitle=(info.get("subtitle") or "").strip(),
            authors=[a for a in (info.get("authors") or []) if isinstance(a, str)],
            publisher=(info.get("publisher") or "").strip(),
            published_date=(info.get("publishedDate") or "").strip(),
            isbn13=isbn13,
            isbn10=isbn10,
            page_count=info.get("pageCount"),
            language=(info.get("language") or "").strip(),
            image_links={
                k: v for k, v in (info.get("imageLinks") or {}).items() if isinstance(v, str)
            },
        )

