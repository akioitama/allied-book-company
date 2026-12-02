"""Create, run, pause and resume cover-import jobs.

A job is a row in `amazon_isbn_jobs`; its rows are `amazon_isbn_items`. The
runner here owns the only background task in the process (one per job id), so:

* the API never blocks on a long job — it starts the task and returns;
* the admin page can be closed and reopened: progress lives in Postgres;
* if the API restarts mid-job, `resume_interrupted()` flips the job to a
  resumable state and, when it was auto-starting, picks it up again;
* only rows in `Pending` are processed, so a resumed job never repeats an
  upload or a database update that already finished.

Concurrency: marketplace requests are serial (the rate limiter), but a job
commits its counters and cursor after each batch, which bounds the work lost if
the process dies.
"""

from __future__ import annotations

import asyncio
import logging
import traceback
from types import SimpleNamespace
from typing import Any, Optional

from app.core.config import settings
from app.services.cover_import import provenance, statuses
from app.services.cover_import.http import RateLimiter
from app.services.cover_import.matching import ProductListing
from app.services.cover_import.runner import CoverImportRunner, RowOutcome
from app.services.cover_import.sheet import ParsedSheet
from app.services.cover_import.strict import (
    StrictResult,
    strict_verify_from_row,
)
from app.services.cover_import.store import (
    ITEMS_TABLE,
    JOBS_TABLE,
    Store,
    StoreError,
    now_iso,
)
from app.services.cover_import.text import snippet
from app.services.cover_import.validate import (
    clean_code,
    clean_isbn,
    isbn10_from_isbn13,
    source_domain,
    validate_row,
)

logger = logging.getLogger(__name__)

_TASKS: dict[str, asyncio.Task] = {}
_JOB_LOCKS: dict[str, asyncio.Lock] = {}


def _lock(job_id: str) -> asyncio.Lock:
    if job_id not in _JOB_LOCKS:
        _JOB_LOCKS[job_id] = asyncio.Lock()
    return _JOB_LOCKS[job_id]


class JobConflict(RuntimeError):
    """The requested transition is not allowed from the job's current state."""


def _approval_cover_source(item: dict) -> str:
    """`books.cover_source` for an approved cover — the source that produced it.

    Google Books is recorded as Google, Open Library as Open Library, the
    marketplace as Amazon. An unknown origin is never written as Amazon.
    """
    via = str(item.get("match_via") or "").strip().lower()
    if via.startswith("google"):
        return provenance.cover_source_value(provenance.GOOGLE_BOOKS)
    if via.startswith("openlibrary") or via.startswith("open-library"):
        return provenance.cover_source_value(provenance.OPEN_LIBRARY)
    if via.startswith("manual"):
        return provenance.cover_source_value(provenance.MANUAL)
    return provenance.cover_source_value(provenance.AMAZON)


def _approval_key_suffix(item: dict) -> str:
    """Storage-key suffix of the producing source (Amazon keeps the bare key)."""
    via = str(item.get("match_via") or "").strip().lower()
    if via.startswith("google"):
        return provenance.GOOGLE_BOOKS
    if via.startswith("openlibrary") or via.startswith("open-library"):
        return provenance.OPEN_LIBRARY
    return ""


def reviewer_for(item: dict, *, history: list[dict]) -> dict[str, Any]:
    """Item dict shaped for `CoverImportRunner.fetch_and_apply` after a review."""
    level = str(item.get("verification") or "").split(" ")[0]
    return {
        **item,
        "history": history,
        "verdict": SimpleNamespace(level=level or "isbn_verified", isbn_ok=level == "isbn_verified"),
    }


def approved_strict_gate(item: dict, live: dict[str, Any]) -> StrictResult:
    """Re-run the strict gate against the LIVE row for an admin approval.

    The person approves a specific pair (candidate vs the cover that was shown).
    If the book has since changed, `fetch_and_apply` refuses the write; if the
    candidate still contradicts the live metadata (wrong ISBN, different
    publisher, another edition) the approval is refused as well. Only fields the
    live row never had are not treated as contradictions here — including the
    binding, because the person approving is the one confirming the physical
    edition.
    """
    listing = ProductListing(
        title=item.get("product_title") or "",
        author=item.get("product_author") or "",
        publisher=item.get("product_publisher") or "",
        year=item.get("product_year") or "",
        binding=item.get("product_binding") or "",
        isbn13=item.get("product_isbn") or "",
        isbn10="",
    )
    return strict_verify_from_row(live, listing, require_stock_metadata=False, require_binding=False)


def page_for_review(item: dict) -> SimpleNamespace:
    image_url = item.get("product_image_url") or ""
    return SimpleNamespace(
        image_candidates=[image_url] if image_url else [],
        isbn13=item.get("product_isbn") or item.get("isbn"),
        isbn10=item.get("isbn10"),
        asin=item.get("product_asin"),
        title=item.get("product_title"),
        url=item.get("product_url"),
    )


class JobManager:
    def __init__(self, store: Store, limiter: RateLimiter) -> None:
        self.store = store
        self.limiter = limiter
        self.runner = CoverImportRunner(store, limiter)

    # ------------------------------------------------------------------
    # creating a job from an upload (preview stage)
    # ------------------------------------------------------------------
    async def create_job(
        self,
        sheet: ParsedSheet,
        *,
        filename: Optional[str],
        label: str,
        params: dict[str, Any],
        actor: str,
    ) -> dict[str, Any]:
        if not sheet.rows:
            raise ValueError("The file has no data rows below the header.")

        item_rows: list[dict[str, Any]] = []
        for row in sheet.rows:
            item_rows.append(self._item_from_row(row))

        created = await self.store.insert(
            JOBS_TABLE,
            {
                "label": (label or filename or "Cover import")[:120],
                "filename": (filename or "")[:200],
                "status": "preview",
                "params": params,
                "source_headers": sheet.headers,
                "missing_headers": sheet.missing_headers,
                "total": len(item_rows),
                "created_by": actor,
                "created_at": now_iso(),
                "updated_at": now_iso(),
            },
            returning=True,
        )
        if not created:
            raise StoreError("the job could not be created")
        job_id = created[0]["id"]

        chunk = 200
        try:
            for start in range(0, len(item_rows), chunk):
                batch = [{**row, "job_id": job_id} for row in item_rows[start : start + chunk]]
                await self.store.insert(ITEMS_TABLE, batch)
        except StoreError:
            await self.store.delete(JOBS_TABLE, {"id": f"eq.{job_id}"})
            raise
        return await self.get_job(job_id)

    @staticmethod
    def _item_from_row(row) -> dict[str, Any]:
        """One CSV line -> one `amazon_isbn_items` row (all 14 columns kept)."""
        values = row.values
        issues = validate_row(values)
        code = clean_code(values.get("CODE"))
        isbn = clean_isbn(values.get("ISBN"))
        domain, _ = source_domain(values.get("WEB LINK"))
        isbn10 = isbn10_from_isbn13(isbn) if isbn and len(isbn) == 13 else isbn
        status = statuses.PENDING if issues.ok else statuses.FAILED
        return {
            "line_number": row.line_number,
            "code": code,
            "isbn": isbn,
            "isbn10": isbn10,
            "category": values.get("CATEGORY", ""),
            "subject": values.get("SUBJECT", ""),
            "author": values.get("AUTHOR", ""),
            "title": values.get("TITLE", ""),
            "binding": values.get("BINDING", ""),
            "year": values.get("YEAR", ""),
            "publishers": values.get("PUBLISHERS", ""),
            "cur": values.get("CUR", ""),
            "list_price": values.get("LIST PRICE", ""),
            "conversion": values.get("CONVERSION", ""),
            "qty": values.get("QTY", ""),
            "web_link": values.get("WEB LINK", ""),
            "source_domain": domain,
            "status": status,
            "stage_detail": "Ready to search" if issues.ok else issues.join(),
            "error_message": None if issues.ok else issues.join(),
            "verification": "pending" if issues.ok else "invalid row",
            "review_reason": None if issues.ok else issues.join(),
            "history": [
                {
                    "at": now_iso(),
                    "status": status,
                    "detail": "Parsed from the uploaded file"
                    if issues.ok
                    else issues.join(),
                }
            ],
        }

    # ------------------------------------------------------------------
    # reading
    # ------------------------------------------------------------------
    async def get_job(self, job_id: str) -> dict[str, Any]:
        job = await self.store.select_one(JOBS_TABLE, {"id": f"eq.{job_id}", "select": "*"})
        if not job:
            raise LookupError("Job not found")
        return {**job, "counts": await self.counts(job_id)}

    async def _counts_by_status(self, job_id: str) -> dict[str, int]:
        """Exact per-status counts (paged, so it never stalls on a 1,000-row cap)."""
        seen: dict[str, int] = {}
        offset = 0
        while True:
            rows = await self.store.select(
                ITEMS_TABLE,
                {
                    "select": "status",
                    "job_id": f"eq.{job_id}",
                    "order": "line_number",
                    "limit": "1000",
                    "offset": str(offset),
                },
            )
            for row in rows:
                key = row.get("status") or statuses.PENDING
                seen[key] = seen.get(key, 0) + 1
            if len(rows) < 1000:
                break
            offset += len(rows)
        return seen

    async def counts(self, job_id: str) -> dict[str, int]:
        seen = await self._counts_by_status(job_id)
        base = {status: 0 for status in statuses.ALL_STATUSES}
        base.update(seen)
        base["total"] = sum(seen.values())
        base["done"] = sum(base.get(s, 0) for s in statuses.TERMINAL)
        base["updated"] = base.get(statuses.DB_UPDATED, 0)
        return base



    async def list_items(
        self,
        job_id: str,
        *,
        status: Optional[str] = None,
        q: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        filters: dict[str, str] = {"job_id": f"eq.{job_id}"}
        if status and status in statuses.ALL_STATUSES:
            filters["status"] = f"eq.{status}"
        if q:
            needle = q.strip().replace(",", " ").replace("*", "")[:60]
            filters["or"] = (
                f"(code.ilike.*{needle}*,isbn.ilike.*{needle}*,title.ilike.*{needle}*,"
                f"product_title.ilike.*{needle}*)"
            )
        rows = await self.store.select(
            ITEMS_TABLE,
            {
                **filters,
                "select": "*",
                "order": "line_number.asc",
                "limit": str(max(1, min(limit, 200))),
                "offset": str(max(0, offset)),
            },
        )
        matching = await self.store.select(
            ITEMS_TABLE, {**filters, "select": "id", "limit": "20000"}
        )
        return {"items": rows, "total": len(matching)}

    async def get_item(self, item_id: str) -> dict[str, Any]:
        item = await self.store.select_one(ITEMS_TABLE, {"id": f"eq.{item_id}", "select": "*"})
        if not item:
            raise LookupError("Item not found")
        return item

    async def list_jobs(self, limit: int = 30) -> list[dict[str, Any]]:
        return await self.store.select(
            JOBS_TABLE,
            {"select": "*", "order": "created_at.desc", "limit": str(max(1, min(limit, 100)))},
        )

    # ------------------------------------------------------------------
    # running
    # ------------------------------------------------------------------
    def is_running(self, job_id: str) -> bool:
        task = _TASKS.get(job_id)
        return bool(task and not task.done())

    def any_running(self) -> Optional[str]:
        for job_id, task in _TASKS.items():
            if task and not task.done():
                return job_id
        return None

    async def _load_job(self, job_id: str) -> dict[str, Any]:
        job = await self.store.select_one(JOBS_TABLE, {"id": f"eq.{job_id}", "select": "*"})
        if not job:
            raise LookupError("Job not found")
        return job

    async def start(self, job_id: str, *, resume: bool = False) -> dict[str, Any]:
        job = await self._load_job(job_id)
        if job["status"] == "running" and self.is_running(job_id):
            return await self.get_job(job_id)
        allowed = {"running", "interrupted", "paused"} if resume else {"preview", "interrupted", "paused"}
        if job["status"] not in allowed:
            raise JobConflict(f"Cannot start a job in state '{job['status']}'")
        other = self.any_running()
        if other and other != job_id:
            raise JobConflict(
                "Another cover import is already running — marketplaces are searched one "
                "request at a time, so only one job can run."
            )
        patch: dict[str, Any] = {
            "status": "running",
            "params": {**(job.get("params") or {}), "auto_start": True},
            "error": None,
            "updated_at": now_iso(),
        }
        if not job.get("started_at"):
            patch["started_at"] = now_iso()
        await self.store.patch(JOBS_TABLE, {"id": f"eq.{job_id}"}, patch)
        self._spawn(job_id, resumed=resume)
        return await self.get_job(job_id)

    def start_in_foreground(self, job_id: str) -> None:
        """Start a job and let a CLI process keep the API (and the job) alive.

        `run_cover_import_job` runs the FastAPI app; the job must be owned by a
        task that the *app* does not tear down when the request returns, so it
        is created without the lifespan shutdown cancelling it early.
        """
        self._spawn(job_id, resumed=False)

    def _spawn(self, job_id: str, *, resumed: bool) -> None:
        if self.is_running(job_id):
            return
        task = asyncio.create_task(self._run(job_id, resumed=resumed), name=f"cover-import-{job_id}")
        _TASKS[job_id] = task

        def _forget(_t: asyncio.Task) -> None:
            _TASKS.pop(job_id, None)

        task.add_done_callback(_forget)

    async def pause(self, job_id: str) -> dict[str, Any]:
        job = await self._load_job(job_id)
        if job["status"] not in ("running", "interrupted"):
            raise JobConflict(f"Job is not running (state '{job['status']}')")
        await self.store.patch(
            JOBS_TABLE,
            {"id": f"eq.{job_id}"},
            {"status": "paused", "updated_at": now_iso()},
        )
        return await self.get_job(job_id)

    async def cancel(self, job_id: str) -> dict[str, Any]:
        job = await self._load_job(job_id)
        if job["status"] in {"completed", "cancelled"}:
            return await self.get_job(job_id)
        await self.store.patch(
            JOBS_TABLE,
            {"id": f"eq.{job_id}"},
            {
                "status": "cancelled",
                "finished_at": now_iso(),
                "updated_at": now_iso(),
                "params": {**(job.get("params") or {}), "auto_start": False},
            },
        )
        return await self.get_job(job_id)

    # ------------------------------------------------------------------
    # the worker
    # ------------------------------------------------------------------
    async def _run(self, job_id: str, *, resumed: bool) -> None:
        lock = _lock(job_id)
        if lock.locked():
            return
        async with lock:
            try:
                await self._loop(job_id, resumed=resumed)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 — the job must record its own failure
                logger.exception("cover import job %s crashed", job_id)
                try:
                    await self.store.patch(
                        JOBS_TABLE,
                        {"id": f"eq.{job_id}"},
                        {
                            "status": "failed",
                            "error": snippet(f"{exc.__class__.__name__}: {exc}", 500),
                            "updated_at": now_iso(),
                        },
                    )
                except Exception:  # noqa: BLE001
                    logger.exception("could not record the failure of job %s", job_id)

    async def _loop(self, job_id: str, *, resumed: bool) -> None:
        job = await self._load_job(job_id)
        batch_size = int((job.get("params") or {}).get("batch_size") or settings.amazon_batch_size)
        batch_size = max(1, min(batch_size, 200))
        self.limiter.set_pace((job.get("params") or {}).get("request_delay"))
        logger.info("cover import %s starting (resumed=%s, batch=%s)", job_id, resumed, batch_size)
        # A fresh run gets a fresh lookup cache: within one job, two CODEs that
        # share an ISBN reuse one Google lookup; across jobs nothing is reused.
        # Only when the Google fallback is active: building the resolver would
        # otherwise create a second HTTP client for nothing.
        if settings.cover_fallback_enabled:
            self.runner.resolver.clear_cache()
            # D3/D4: restore the durable quota counter + cool-down for this job,
            # so a resumed run continues from the persisted state instead of a
            # fresh budget. `google_request_cap` (optional, per job) hard-caps
            # how many Google requests THIS batch may spend, on top of the
            # application-wide daily budget.
            cap = (job.get("params") or {}).get("google_request_cap")
            self.runner.bind_google_quota(
                job_id, job_limit=int(cap) if cap else None
            )
            # Phase 6: per-job Amazon request cap (no shared counter exists for
            # Amazon, so this is a simple per-job budget).
            amazon_cap = (job.get("params") or {}).get("amazon_request_cap")
            self.runner.bind_amazon_cap(job_id, int(amazon_cap) if amazon_cap else None)
        else:
            amazon_cap = (job.get("params") or {}).get("amazon_request_cap")
            self.runner.bind_amazon_cap(job_id, int(amazon_cap) if amazon_cap else None)

        while True:
            job = await self._load_job(job_id)
            if job["status"] != "running":
                logger.info("cover import %s stopped in state %s", job_id, job["status"])
                return
            pending = await self.store.select(
                ITEMS_TABLE,
                {
                    "select": "*",
                    "job_id": f"eq.{job_id}",
                    "status": f"eq.{statuses.PENDING}",
                    "order": "line_number.asc",
                    "limit": str(batch_size),
                },
            )
            if not pending:
                await self._complete(job_id)
                return
            for item in pending:
                if (await self._load_job(job_id))["status"] != "running":
                    return
                await self._process_one(job_id, item, job_params=job.get("params") or {})
            await self.sync_counters(job_id, last_line=pending[-1]["line_number"])

    async def _process_one(self, job_id: str, item: dict[str, Any], *, job_params: dict) -> None:
        try:
            outcome: RowOutcome = await self.runner.process_row(
                {**item, "job_params": job_params}
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — one row must never stop the job
            logger.exception("row %s (%s) failed", item.get("line_number"), item.get("code"))
            message = snippet(
                f"{exc.__class__.__name__}: {exc}\n{traceback.format_exc(limit=2)}", 700
            )
            try:
                await self.store.patch(
                    ITEMS_TABLE,
                    {"id": f"eq.{item['id']}"},
                    {
                        "status": statuses.FAILED,
                        "error_message": message,
                        "processed_at": now_iso(),
                        "updated_at": now_iso(),
                    },
                )
            except Exception:  # noqa: BLE001
                logger.exception("could not record the failure of item %s", item.get("id"))
            return
        logger.info(
            "row %s %s -> %s", item.get("line_number"), item.get("code"), outcome.status
        )

    async def sync_counters(self, job_id: str, *, last_line: int) -> None:
        counts = await self.counts(job_id)
        await self.store.patch(
            JOBS_TABLE,
            {"id": f"eq.{job_id}"},
            {
                "processed": counts["done"],
                "succeeded": counts.get(statuses.DB_UPDATED, 0),
                "needs_review": counts.get(statuses.NEEDS_REVIEW, 0),
                "not_found": counts.get(statuses.NOT_FOUND, 0),
                "failed": counts.get(statuses.FAILED, 0),
                "skipped": counts.get(statuses.SKIPPED, 0),
                "cursor_line": last_line,
                "updated_at": now_iso(),
            },
        )

    async def _complete(self, job_id: str) -> None:
        counts = await self.counts(job_id)
        await self.store.patch(
            JOBS_TABLE,
            {"id": f"eq.{job_id}"},
            {
                "status": "completed",
                "processed": counts["done"],
                "succeeded": counts.get(statuses.DB_UPDATED, 0),
                "needs_review": counts.get(statuses.NEEDS_REVIEW, 0),
                "not_found": counts.get(statuses.NOT_FOUND, 0),
                "failed": counts.get(statuses.FAILED, 0),
                "skipped": counts.get(statuses.SKIPPED, 0),
                "finished_at": now_iso(),
                "updated_at": now_iso(),
            },
        )

    # ------------------------------------------------------------------
    # manual review
    # ------------------------------------------------------------------
    async def review(self, item_id: str, action: str, *, note: Optional[str] = None) -> dict[str, Any]:
        """Approve / reject / skip / retry one item after looking at the pair."""
        if action not in (statuses.APPROVE, statuses.REJECT, statuses.SKIP, statuses.RETRY):
            raise ValueError(f"unknown action {action!r}")
        item = await self.get_item(item_id)
        if item.get("status") not in (
            statuses.NEEDS_REVIEW,
            statuses.FAILED,
            statuses.NOT_FOUND,
            statuses.DB_UPDATED,
            statuses.SKIPPED,
        ):
            raise JobConflict(f"Item is '{item.get('status')}' — nothing to review")

        history = list(item.get("history") or [])
        label = f"Admin action: {action}" + (f" — {note}" if note else "")
        history.append({"at": now_iso(), "status": item.get("status"), "detail": label})

        if action == statuses.APPROVE:
            if item.get("status") == statuses.DB_UPDATED:
                return item
            await self._guard_item(item)
            outcome = await self._approve(item, history)
            history.append({"at": now_iso(), "status": outcome.status, "detail": outcome.detail or ""})
            await self._patch_item(
                item_id,
                history,
                status=outcome.status,
                error_message=outcome.error,
                stage_detail=outcome.detail,
                processed_at=now_iso(),
            )
        elif action == statuses.RETRY:
            history.append({"at": now_iso(), "status": statuses.PENDING, "detail": "Retry requested"})
            await self._patch_item(
                item_id,
                history,
                status=statuses.PENDING,
                stage_detail="Queued for a retry",
                error_message=None,
                review_reason=None,
                processed_at=None,
            )
        elif action == statuses.SKIP:
            history.append({"at": now_iso(), "status": statuses.SKIPPED, "detail": "Skipped"})
            await self._patch_item(
                item_id, history, status=statuses.SKIPPED, stage_detail="Skipped by admin",
                processed_at=now_iso(),
            )
        else:  # reject
            history.append({"at": now_iso(), "status": statuses.FAILED, "detail": "Rejected"})
            await self._patch_item(
                item_id,
                history,
                status=statuses.FAILED,
                error_message="Rejected by admin — the existing cover was kept",
                processed_at=now_iso(),
            )
        return await self.get_item(item_id)

    async def _patch_item(self, item_id: str, history: list[dict], **patch: Any) -> None:
        await self.store.patch(
            ITEMS_TABLE,
            {"id": f"eq.{item_id}"},
            {**patch, "history": history[-80:], "updated_at": now_iso()},
        )

    async def _guard_item(self, item: dict[str, Any]) -> None:
        """An approval still needs a verified ISBN match and a known book row."""
        if not item.get("book_id"):
            raise JobConflict("This item is not linked to an inventory row — approve is not possible")
        if not item.get("product_image_url"):
            raise JobConflict("There is no retrieved cover to apply for this item")
        level = str(item.get("verification") or "").split(" ")[0]
        if level != "isbn_verified":
            raise JobConflict(
                "The ISBN was not verified for this listing — an ISBN mismatch is never "
                "approved automatically"
            )


    async def _approve(self, item: dict[str, Any], history: list[dict]) -> RowOutcome:
        """Upload the reviewed cover and, once verified, update the book row.

        The write still goes through `fetch_and_apply`, so it re-reads the live
        book, refuses to replace a marketplace cover and re-runs the strict gate
        against the live metadata before the conditional UPDATE.
        """
        try:
            live = await self.store.get_live_cover(item["book_id"]) or {}
        except StoreError:
            live = {}
        strict = approved_strict_gate(item, live) if live else None
        return await self.runner.fetch_and_apply(
            reviewer_for(item, history=history),
            page_for_review(item),
            cover_source=_approval_cover_source(item),
            key_suffix=_approval_key_suffix(item),
            strict=strict,
            approved=True,
        )

    # ------------------------------------------------------------------
    # startup / shutdown
    # ------------------------------------------------------------------
    async def resume_interrupted(self) -> list[str]:
        """After an API restart: flag stale 'running' jobs, resume auto-start ones.

        Also restarts a job that is `paused`/`interrupted` but was left with
        `auto_start` on (a long bulk run the admin wants to keep going across
        restarts) — that is how a multi-day pass survives a reboot.
        """
        rows = await self.store.select(
            JOBS_TABLE,
            {
                "select": "id,status,params",
                "status": "in.(running,interrupted,paused)",
                "order": "created_at.desc",
                "limit": "50",
            },
        )
        resumed: list[str] = []
        for job in rows:
            job_id = job["id"]
            if self.is_running(job_id):
                continue
            auto = bool((job.get("params") or {}).get("auto_start"))
            if job["status"] == "running":
                await self.store.patch(
                    JOBS_TABLE,
                    {"id": f"eq.{job_id}"},
                    {
                        "status": "interrupted",
                        "error": "The API restarted while this job was running",
                        "updated_at": now_iso(),
                    },
                )
            if not auto:
                continue
            if resumed:  # one job at a time
                continue
            try:
                await self.start(job_id, resume=True)
                resumed.append(job_id)
            except (JobConflict, StoreError) as exc:
                logger.warning("could not resume job %s: %s", job_id, exc)
        return resumed

    async def watchdog_tick(self) -> Optional[str]:
        """Keep a long run alive: restart any auto-start job that lost its task.

        Runs every few minutes from the API process. If the background task for
        a job that should be running has died (an unhandled error, an event-loop
        hiccup, a laptop waking up), the job is picked up again from its first
        `Pending` row — finished rows are never repeated.
        """
        if any(t and not t.done() for t in _TASKS.values()):
            return None
        rows = await self.store.select(
            JOBS_TABLE,
            {
                "select": "id,status,params",
                "status": "in.(running,interrupted)",
                "order": "updated_at.desc",
                "limit": "10",
            },
        )
        for job in rows:
            job_id = job["id"]
            if self.is_running(job_id):
                return None
            if not (job.get("params") or {}).get("auto_start"):
                continue
            try:
                await self.start(job_id, resume=True)
                logger.info("watchdog restarted cover import %s", job_id)
                return job_id
            except (JobConflict, StoreError) as exc:
                logger.warning("watchdog could not restart %s: %s", job_id, exc)
        return None

    async def shutdown(self) -> None:
        """Stop tasks cleanly and leave every job resumable."""
        active = [(job_id, task) for job_id, task in _TASKS.items() if task and not task.done()]
        for job_id, _task in active:
            try:
                job = await self._load_job(job_id)
                await self.store.patch(
                    JOBS_TABLE,
                    {"id": f"eq.{job_id}"},
                    {
                        "status": "interrupted",
                        "params": {**(job.get("params") or {}), "auto_start": True},
                        "error": "The API stopped while this job was running",
                        "updated_at": now_iso(),
                    },
                )
            except Exception:  # noqa: BLE001 — best effort while shutting down
                logger.exception("could not mark job %s as interrupted", job_id)
        for _job_id, task in active:
            task.cancel()
        for _job_id, task in active:
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:  # noqa: BLE001
                logger.exception("job task ended with an error during shutdown")
