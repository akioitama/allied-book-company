"""Open Library — optional third source, only when explicitly enabled.

Uses two public endpoints keyed strictly by ISBN:
* `https://openlibrary.org/isbn/{isbn}.json` — edition metadata (title,
  publishers, publish date, number of pages);
* `https://covers.openlibrary.org/b/isbn/{isbn}-L.jpg?default=false` — the
  largest cover, which 404s instead of returning Open Library's blank 1×1 gif.

`default=false` matters: without it a missing cover arrives as a tiny valid GIF
that would otherwise be uploaded as a "cover".

Open Library does not publish a per-key quota for these endpoints, but its usage
guidance asks bulk clients to be gentle: requests are spaced
(`COVER_FALLBACK_OPENLIBRARY_DELAY`, default 1.5 s), a `User-Agent` naming the
site is sent, and the source stays **off** until the admin confirms the terms
(`COVER_FALLBACK_OPENLIBRARY_ENABLED=true`).
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx

from app.core.config import settings
from app.services.cover_import.validate import isbn10_from_isbn13

logger = logging.getLogger(__name__)

EDITION_URL = "https://openlibrary.org/isbn/{isbn}.json"
COVER_BY_ID = "https://covers.openlibrary.org/b/id/{cover_id}-L.jpg?default=false"
USER_AGENT = "AlliedBookCoCoverImport/1.0 (https://www.alliedbook.com)"
_TIMEOUT = 20.0


class OpenLibraryUnavailable(RuntimeError):
    """Disabled, rate-limited or transport failure."""


@dataclass
class OpenLibraryEdition:
    edition_id: str
    title: str = ""
    subtitle: str = ""
    publishers: list[str] = field(default_factory=list)
    publish_date: str = ""
    isbn13: str = ""
    isbn10: str = ""
    pages: Optional[int] = None
    cover_ids: list[int] = field(default_factory=list)
    work_cover_ids: list[int] = field(default_factory=list)
    work_id: str = ""

    @property
    def publisher_text(self) -> str:
        return ", ".join(self.publishers)

    def image_candidates(self) -> list[str]:
        """Real cover ids only — never the ISBN endpoint.

        The `/b/isbn/{isbn}` endpoint does not 404 for a missing cover; it can
        answer with a blank placeholder image, which must never be stored as a
        cover. Open Library lists genuine covers in the edition's `covers`
        array, so that is the only source of candidate images here.

        Open Library's own guidance is to keep requests light and reuse what you
        fetched; the caller paces requests and the covers are re-hosted once, so
        no client ever hits Open Library again.
        """
        return [
            COVER_BY_ID.format(cover_id=cover_id) for cover_id in self.cover_ids if cover_id
        ]

    def work_candidates(self) -> list[str]:
        """Work-level covers — **never** used automatically.

        A work cover is the *first* cover Open Library recorded for the work; it
        may belong to another edition. It is reported so an admin can look at it
        during manual review, but the resolver refuses it for automatic use.
        """
        return [
            COVER_BY_ID.format(cover_id=cover_id)
            for cover_id in self.work_cover_ids
            if cover_id and cover_id not in self.cover_ids
        ]


class OpenLibraryClient:
    """Serialised Open Library lookups (one instance per process)."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        self._last_call = 0.0

    @property
    def enabled(self) -> bool:
        return bool(settings.cover_fallback_openlibrary_enabled)

    async def by_isbn(self, isbn: str) -> Optional[OpenLibraryEdition]:
        if not self.enabled:
            raise OpenLibraryUnavailable(
                "Open Library is disabled (set COVER_FALLBACK_OPENLIBRARY_ENABLED=true "
                "after confirming its usage terms)"
            )
        delay = max(0.0, settings.cover_fallback_openlibrary_delay)
        wait = delay - (time.time() - self._last_call)
        if wait > 0:
            await asyncio.sleep(wait)
        try:
            res = await self._client.get(
                EDITION_URL.format(isbn=isbn),
                headers={"User-Agent": USER_AGENT},
                timeout=_TIMEOUT,
                follow_redirects=True,
            )
        except httpx.HTTPError as exc:
            raise OpenLibraryUnavailable(
                f"Open Library request failed: {exc.__class__.__name__}"
            ) from exc
        finally:
            self._last_call = time.time()

        if res.status_code == 404:
            return None
        if res.status_code == 429:
            raise OpenLibraryUnavailable("Open Library rate limit (HTTP 429)")
        if res.status_code != 200:
            raise OpenLibraryUnavailable(f"Open Library HTTP {res.status_code}")

        data: dict[str, Any] = res.json() or {}
        identifiers = {k: v for k, v in (data.get("identifiers") or {}).items()}
        isbn13 = (identifiers.get("isbn_13") or [""])[0]
        isbn10 = (identifiers.get("isbn_10") or [""])[0]
        covers = [c for c in (data.get("covers") or []) if isinstance(c, int) and c > 0]
        work_key = ""
        works = data.get("works") or []
        if works and isinstance(works[0], dict):
            work_key = str(works[0].get("key") or "")

        edition = OpenLibraryEdition(
            edition_id=str(data.get("key") or "").rsplit("/", 1)[-1],
            title=(data.get("title") or data.get("full_title") or "").strip(),
            subtitle=(data.get("subtitle") or "").strip(),
            publishers=[p for p in (data.get("publishers") or []) if isinstance(p, str)],
            publish_date=(data.get("publish_date") or "").strip(),
            isbn13=isbn13 or (isbn if len(isbn) == 13 else (isbn10_from_isbn13(isbn) or "")),
            isbn10=isbn10,
            pages=data.get("number_of_pages")
            if isinstance(data.get("number_of_pages"), int)
            else None,
            cover_ids=covers,
            work_id=work_key.rsplit("/", 1)[-1],
        )

        # Only when the edition itself has no cover: note the work-level cover
        # for manual review. It is never used automatically (it may be another
        # edition's artwork), so it is recorded separately from `cover_ids`.
        if not edition.cover_ids and work_key:
            work = await self._get_json(work_key)
            if work:
                edition.work_cover_ids = [
                    c for c in (work.get("covers") or []) if isinstance(c, int) and c > 0
                ][:1]
        return edition

    async def _get_json(self, url: str) -> Optional[dict[str, Any]]:
        """Small paced GET for the same host (used for work records)."""
        await asyncio.sleep(max(0.0, settings.cover_fallback_openlibrary_delay))
        try:
            res = await self._client.get(
                url if url.startswith("http") else f"https://openlibrary.org{url}",
                headers={"User-Agent": USER_AGENT},
                timeout=_TIMEOUT,
                follow_redirects=True,
            )
        except httpx.HTTPError:
            return None
        finally:
            self._last_call = time.time()
        if res.status_code != 200:
            return None
        try:
            return res.json() or {}
        except ValueError:
            return None
