"""Persistence for cover-import jobs (Supabase PostgREST, service-role key).

Two rules this module is responsible for:

1. **`books` is only ever touched through `update_cover()`**, which sends
   exactly three columns (`cover_image_url`, `cover_source`, `cover_checked_at`)
   and always targets a single row id. No other inventory column is in the
   payload — the request shape makes that impossible.
2. **Jobs/items live in their own tables** (migration 008). Every call is a small
   REST request with `return=minimal` unless the caller needs the row back, so a
   long job stays responsive.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

BOOKS_TABLE = "books"
JOBS_TABLE = "amazon_isbn_jobs"
ITEMS_TABLE = "amazon_isbn_items"
SEARCHES_TABLE = "amazon_isbn_searches"
# Shared daily Google quota (migration 010).
QUOTA_DAILY_TABLE = "cover_import_quota_daily"
QUOTA_USAGE_TABLE = "cover_import_quota_usage"

# The only book columns this feature may write.
COVER_COLUMNS = ("cover_image_url", "cover_source", "cover_checked_at")

# Columns read for a book record. `books` has no `binding`/`publishers`/`year`:
# binding is `format`, publisher is `metadata->>publisher_name`, year is
# `publish_year` (verified against the live schema). A select naming a column
# that does not exist fails the whole request, so this list is exact.
BOOK_SELECT = (
    "id,slug,title,author,format,publish_year,isbn,isbn13,"
    "cover_image_url,cover_source,metadata"
)


class StoreError(RuntimeError):
    """Supabase answered with an error."""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class BookLookup:
    """Resolve a stock row (CODE + ISBN) to exactly one production `books` row.

    The catalogue is read once (paged, read-only) and indexed two ways, which is
    cheaper and more predictable than one query per ISBN:

    * ISBN-13 *and* ISBN-10 forms of `books.isbn` / `books.isbn13`;
    * `metadata->>'sku'`, upper-cased (how every stock/subject import wrote CODE).

    Matching is deliberately strict, because a wrong match would mean writing a
    cover onto someone else's book:

    1. CODE + ISBN agree                       -> `code+isbn`
    2. one book owns the ISBN, CODE must then also agree or be absent -> `isbn`
    3. several books share the ISBN            -> title must pick exactly one
    4. ISBN unknown, CODE unique                -> `code` (ISBN then checked)

    Anything else returns no book and a human-readable note.
    """

    SELECT = (
        "id,slug,title,author,format,publish_year,isbn,isbn13,"
        "cover_image_url,cover_source,metadata"
    )

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def all_books(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            res = await self._client.get(
                f"{(settings.supabase_url or '').rstrip('/')}/rest/v1/{BOOKS_TABLE}",
                params={"select": self.SELECT, "order": "id", "limit": "1000", "offset": str(offset)},
                headers={
                    "apikey": settings.supabase_service_role_key,
                    "Authorization": f"Bearer {settings.supabase_service_role_key}",
                },
                timeout=120.0,
            )
            if res.status_code >= 400:
                raise StoreError(f"GET {BOOKS_TABLE} -> {res.status_code}: {res.text[:300]}")
            batch = res.json() or []
            rows.extend(batch)
            if len(batch) < 1000:
                break
            offset += len(batch)
        return rows

    @staticmethod
    def index(books: list[dict[str, Any]]) -> tuple[dict[str, list[dict]], dict[str, list[dict]]]:
        from app.services.cover_import.matching import isbn_variants

        by_isbn: dict[str, list[dict[str, Any]]] = {}
        by_sku: dict[str, list[dict[str, Any]]] = {}
        for book in books:
            for key in isbn_variants(book.get("isbn"), book.get("isbn13")):
                by_isbn.setdefault(key, []).append(book)
            metadata = book.get("metadata") if isinstance(book.get("metadata"), dict) else {}
            sku = str((metadata or {}).get("sku") or "").strip().upper()
            if sku:
                by_sku.setdefault(sku, []).append(book)
        return by_isbn, by_sku

    @staticmethod
    def resolve(
        by_isbn: dict[str, list[dict]],
        by_sku: dict[str, list[dict]],
        isbn: str,
        code: str,
        title: str = "",
    ) -> tuple[Optional[dict], str, str]:
        from app.services.cover_import.matching import isbn_variants
        from app.services.cover_import.title_match import norm_text

        wanted = isbn_variants(isbn)
        candidates: list[dict] = []
        seen: set[str] = set()
        for key in wanted:
            for book in by_isbn.get(key, []):
                if book["id"] not in seen:
                    seen.add(book["id"])
                    candidates.append(book)
        sku_hits = by_sku.get((code or "").upper(), [])

        if candidates and sku_hits:
            both = [b for b in candidates if b["id"] in {s["id"] for s in sku_hits}]
            if len(both) == 1:
                return both[0], "code+isbn", "CODE and ISBN both agree"
        if len(candidates) == 1:
            book = candidates[0]
            book_sku = str(((book.get("metadata") or {}).get("sku") or "")).strip().upper()
            if book_sku and book_sku != (code or "").upper():
                return None, "", (f"ISBN {isbn} belongs to book with CODE {book_sku}, "
                                  f"not the sheet's CODE {code}")
            return book, "isbn", "ISBN matched" + ("" if book_sku else " (book has no CODE)")
        if len(candidates) > 1:
            wanted_title = norm_text(title)
            same_title = [b for b in candidates if norm_text(b.get("title")) == wanted_title]
            if len(same_title) == 1:
                return same_title[0], "isbn+title", f"{len(candidates)} books share the ISBN; title picks one"
            return None, "", f"{len(candidates)} production books share ISBN {isbn} and none is unambiguous"
        if len(sku_hits) == 1:
            book = sku_hits[0]
            book_isbns = isbn_variants(book.get("isbn"), book.get("isbn13"))
            if wanted and book_isbns and not (wanted & book_isbns):
                return None, "", (f"CODE {code} resolves to a book with a different ISBN "
                                  f"({sorted(book_isbns)[0]})")
            return book, "code", "CODE matched; ISBN absent from the record"
        if len(sku_hits) > 1:
            return None, "", f"{len(sku_hits)} production books carry CODE {code}"
        return None, "", f"no production book carries ISBN {isbn} or CODE {code}"


class Store:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        self._base = (settings.supabase_url or "").rstrip("/")
        self._key = settings.supabase_service_role_key
        if not self._base or not self._key:
            raise StoreError("Supabase is not configured (SUPABASE_URL / service role key)")

    # -- low level ------------------------------------------------------
    def _table_url(self, table: str) -> str:
        return f"{self._base}/rest/v1/{table}"

    async def _request(
        self,
        method: str,
        table: str,
        *,
        params: Optional[dict[str, str]] = None,
        json: Any = None,
        prefer: str = "return=minimal",
        timeout: float = 30.0,
    ) -> httpx.Response:
        headers = {
            "apikey": self._key,
            "Authorization": f"Bearer {self._key}",
            "Prefer": prefer,
        }
        if json is not None:
            headers["Content-Type"] = "application/json"
        res = await self._client.request(
            method,
            self._table_url(table),
            params=params,
            json=json,
            headers=headers,
            timeout=timeout,
        )
        if res.status_code >= 400:
            raise StoreError(f"{method} {table} -> {res.status_code}: {res.text[:300]}")
        return res

    async def select(
        self, table: str, params: dict[str, str], *, timeout: float = 30.0
    ) -> list[dict[str, Any]]:
        res = await self._request("GET", table, params=params, prefer="", timeout=timeout)
        return res.json() or []

    async def select_one(self, table: str, params: dict[str, str]) -> Optional[dict[str, Any]]:
        rows = await self.select(table, {**params, "limit": "1"})
        return rows[0] if rows else None

    async def insert(
        self,
        table: str,
        rows: list[dict[str, Any]] | dict[str, Any],
        *,
        returning: bool = False,
    ) -> list[dict[str, Any]]:
        prefer = "return=representation" if returning else "return=minimal"
        res = await self._request("POST", table, json=rows, prefer=prefer)
        return res.json() if returning else []

    async def patch(self, table: str, params: dict[str, str], payload: dict[str, Any]) -> None:
        await self._request("PATCH", table, params=params, json=payload)

    async def upsert(self, table: str, rows: list[dict[str, Any]], on_conflict: str) -> None:
        await self._request(
            "POST",
            table,
            params={"on_conflict": on_conflict},
            json=rows,
            prefer="return=minimal,resolution=merge-duplicates",
        )

    async def delete(self, table: str, params: dict[str, str]) -> None:
        await self._request("DELETE", table, params=params)

    def http_client(self) -> httpx.AsyncClient:
        """The shared client, for the storage helpers in `cover_pipeline`."""
        return self._client

    async def get_book(self, book_id: str) -> Optional[dict[str, Any]]:
        return await self.select_one(
            BOOKS_TABLE,
            {
                "select": BOOK_SELECT,
                "id": f"eq.{book_id}",
            },
        )

    async def get_job_params(self, job_id: str) -> dict[str, Any]:
        """The job's `params` blob (durable quota/cooldown state lives here)."""
        row = await self.select_one(JOBS_TABLE, {"select": "params", "id": f"eq.{job_id}"})
        return (row or {}).get("params") or {}

    async def patch_google_quota(self, job_id: str, state: dict[str, Any]) -> None:
        """Persist Google quota/cooldown state on the **job** row (legacy).

        Superseded by the shared daily counter (`reserve_google_quota`); kept so
        historical job rows keep their existing `params.google_quota` blob and
        older callers still work. Nothing writes to it any more.
        """
        current = await self.get_job_params(job_id)
        await self.patch(
            JOBS_TABLE,
            {"id": f"eq.{job_id}"},
            {"params": {**current, "google_quota": state}, "updated_at": now_iso()},
        )

    # -- shared Google quota (migration 010) -----------------------------
    async def reserve_google_quota(
        self,
        *,
        day: str,
        amount: int,
        limit: int,
        job_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Atomically spend `amount` requests from the shared daily budget.

        Runs `reserve_google_quota` server-side so two workers cannot both be
        granted the last request. Returns the day's fresh counters plus
        `granted` (0 when the budget is spent — the caller defers, it never
        becomes "Not Found").
        """
        payload = {
            "p_day": day,
            "p_amount": max(1, int(amount)),
            "p_limit": max(1, int(limit)),
            "p_job_id": job_id,
        }
        result = await self.rpc("reserve_google_quota", payload)
        row = result[0] if isinstance(result, list) and result else (result or {})
        return row if isinstance(row, dict) else {}

    async def set_google_quota_cooldown(self, *, day: str, until: str) -> None:
        """Persist a 429 cool-down for the shared counter (survives restarts)."""
        await self.rpc("set_google_quota_cooldown", {"p_day": day, "p_until": until})

    async def get_quota_daily(self, *, day: str) -> Optional[dict[str, Any]]:
        return await self.select_one(
            QUOTA_DAILY_TABLE,
            {"select": "*", "quota_day": f"eq.{day}"},
        )

    async def get_quota_usage(self, *, day: str, limit: int = 50) -> list[dict[str, Any]]:
        """Auditable per-job breakdown of the day's Google usage."""
        return await self.select(
            QUOTA_USAGE_TABLE,
            {
                "select": "quota_day,job_id,requests,method,created_at",
                "quota_day": f"eq.{day}",
                "order": "created_at.desc",
                "limit": str(max(1, min(limit, 200))),
            },
        )

    async def rpc(self, function: str, payload: dict[str, Any]) -> Any:
        """Call a Postgres function through PostgREST (`/rest/v1/rpc/<name>`).

        Used for the shared Google quota, where the increment must be a single
        atomic statement instead of a read-modify-write.
        """
        headers = {
            "apikey": self._key,
            "Authorization": f"Bearer {self._key}",
            "Content-Type": "application/json",
        }
        res = await self._client.post(
            f"{self._base}/rest/v1/rpc/{function}",
            json=payload,
            headers=headers,
            timeout=30.0,
        )
        if res.status_code >= 400:
            raise StoreError(f"rpc {function} -> {res.status_code}: {res.text[:300]}")
        try:
            return res.json()
        except ValueError:
            return None

        row, _, _ = await self.find_book(code, None)
        return row

    async def get_live_cover(self, book_id: str) -> Optional[dict[str, Any]]:
        """Just the cover columns of one book — re-read right before a write.

        Used to prove, at write time, that the cover was not changed meanwhile and
        that a marketplace (`amazon-isbn`) cover is never replaced by a fallback.
        """
        return await self.select_one(
            BOOKS_TABLE,
            {
                "select": (
                    "id,title,author,format,publish_year,isbn,isbn13,"
                    "cover_image_url,cover_source,metadata"
                ),
                "id": f"eq.{book_id}",
            },
        )

    # -- books ----------------------------------------------------------
    async def find_book(self, code: str, isbn: Optional[str]) -> tuple[Optional[dict], str, str]:
        """Find the inventory row for a stock CODE.

        Order: `metadata->>'sku' = CODE` (how every stock/subject import wrote
        it) → `metadata->>'sku'` case-insensitive → ISBN, only when the row has
        no sku of its own. Returns (row, matched_by, note).
        """
        params = {
            "select": BOOK_SELECT,
        }
        row = await self.select_one(BOOKS_TABLE, {**params, "metadata->>sku": f"eq.{code}"})
        if row:
            return row, "sku", ""
        row = await self.select_one(BOOKS_TABLE, {**params, "metadata->>sku": f"ilike.{code}"})
        if row:
            return row, "sku", "CODE matched case-insensitively"
        if isbn:
            rows = await self.select(
                BOOKS_TABLE,
                {**params, "or": f"(isbn.eq.{isbn},isbn13.eq.{isbn})", "limit": "5"},
            )
            without_sku = [
                r
                for r in rows
                if not (isinstance(r.get("metadata"), dict) and (r["metadata"] or {}).get("sku"))
            ]
            if len(without_sku) == 1:
                return without_sku[0], "isbn", "Matched by ISBN (this book has no stock CODE)"
            if len(without_sku) > 1:
                return (
                    None,
                    "",
                    f"{len(without_sku)} books share this ISBN and none carries CODE {code}",
                )
        return None, "", f"No inventory record carries CODE {code}"

    async def update_cover(self, book_id: str, *, url: str, source: str) -> bool:
        """Write the cover columns of ONE book. Nothing else is sent."""
        payload = {
            "cover_image_url": url,
            "cover_source": source,
            "cover_checked_at": now_iso(),
        }
        if tuple(payload) != COVER_COLUMNS:
            raise StoreError("refusing to write anything but the cover columns")
        try:
            await self.patch(BOOKS_TABLE, {"id": f"eq.{book_id}"}, payload)
        except StoreError as exc:
            logger.warning("cover update failed for book %s: %s", book_id, exc)
            return False
        return True

    async def update_cover_if_unchanged(
        self, book_id: str, *, url: str, source: str, expected_cover_url: Optional[str]
    ) -> bool:
        """Same three-column write, but only if the cover is still what was shown.

        Used for an admin-approved replacement: if the record changed on the
        site since the comparison was displayed, the write is refused instead
        of silently overwriting someone else's newer cover.
        """
        payload = {
            "cover_image_url": url,
            "cover_source": source,
            "cover_checked_at": now_iso(),
        }
        if tuple(payload) != COVER_COLUMNS:
            raise StoreError("refusing to write anything but the cover columns")
        params = {"id": f"eq.{book_id}"}
        params["cover_image_url"] = (
            f"eq.{expected_cover_url}" if expected_cover_url else "is.null"
        )
        res = await self._request(
            "PATCH", BOOKS_TABLE, params=params, json=payload, prefer="return=representation"
        )
        return bool(res.json())
