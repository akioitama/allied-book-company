"""Admin API for the Amazon ISBN cover import (/admin/cover-import/*).

Mounted under the existing `/admin` prefix; every route requires the dashboard
token (or the legacy admin key). The service-role key, storage writes and the
`books` UPDATE all happen here in the backend — the browser only ever sends the
CSV and receives JSON.
"""

from __future__ import annotations

import logging
from typing import Annotated, Optional

import httpx
from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.core import admin_auth
from app.core.config import settings
from app.services.cover_import import statuses
from app.services.cover_import.http import client_for
from app.services.cover_import.jobs import JobConflict, JobManager
from app.services.cover_import.report import build_report_csv, summary_counts
from app.services.cover_import.sheet import SheetError, parse_upload
from app.services.cover_import.store import ITEMS_TABLE, Store, StoreError

logger = logging.getLogger(__name__)

router = APIRouter()
AdminUser = admin_auth.AdminUser

MAX_ITEMS_EXPORT = 20000
_MANAGER: list[JobManager] = []


def init_manager() -> JobManager:
    """Called from the app lifespan; one manager (one limiter) per process."""
    if not _MANAGER:
        client = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0))
        _MANAGER.append(JobManager(Store(client), client_for()))
    return _MANAGER[0]


def get_manager() -> JobManager:
    if not _MANAGER:
        raise HTTPException(status_code=503, detail="Cover import is not initialized")
    return _MANAGER[0]


def _store_error(exc: Exception) -> HTTPException:
    text = str(exc)
    missing_table = "PGRST205" in text or "does not exist" in text.lower()
    if "amazon_isbn_" in text and missing_table:
        return HTTPException(
            status_code=503,
            detail=(
                "Run supabase/migrations/008_amazon_isbn_cover_jobs.sql in the Supabase "
                "SQL editor first — the cover-import tables do not exist yet."
            ),
        )
    return HTTPException(status_code=502, detail=f"Supabase error: {text[:300]}")


class LoginIn(BaseModel):
    password: str = Field(min_length=1, max_length=200)


@router.post("/cover-import/auth")
def login(body: LoginIn):
    """Password -> short-lived signed token (the password is never stored)."""
    if not admin_auth.admin_configured():
        raise HTTPException(status_code=503, detail="ADMIN_PASSWORD is not configured on the API")
    if not admin_auth.verify_password(body.password):
        logger.warning("cover-import: failed admin login attempt")
        raise HTTPException(status_code=401, detail="Wrong password")
    token, expires = admin_auth.issue_token()
    return {"token": token, "expires_at": expires, "hours": settings.admin_session_hours}


@router.get("/cover-import/sources")
async def source_status(_: AdminUser):
    """Which sources are enabled right now, and why one is not.

    Reports the *real* execution order: `primary` is the WEB LINK marketplace
    (tried first on every row that has a link), `fallbacks` is the verified
    fallback chain that runs only after Amazon yields nothing usable.
    """
    manager = get_manager()
    resolver = manager.runner.resolver
    status = resolver.status()
    status["amazon_creators"] = {
        "enabled": settings.amazon_creators_enabled,
        "eligibility_confirmed": settings.amazon_creators_eligibility_confirmed,
        "credentials_configured": bool(
            settings.amazon_creators_access_key
            and settings.amazon_creators_secret_key
            and settings.amazon_creators_partner_tag
        ),
        "note": (
            "Amazon Creators API replaces the deprecated PA-API 5.0. It needs an "
            "Amazon Associates account with at least 10 qualifying sales in the last "
            "30 days. Until eligibility is confirmed and credentials are set, the "
            "marketplace pages in WEB LINK remain the Amazon method."
        ),
    }

    # The daily Google budget is application-wide (migration 010). Expose the
    # shared counter here so the dashboard reports exactly what the runner
    # spends from; before the migration it is simply absent.
    from app.services.cover_import import quota_state

    try:
        row = await manager.store.get_quota_daily(day=quota_state.quota_date())
        available = True
    except Exception:  # noqa: BLE001 - reporting must never fail the endpoint
        row = None
        available = False
    shared = quota_state.state_from_day_row(row)
    status["google"]["shared_daily"] = {
        "day": shared["counted_on"],
        "limit": shared["limit"],
        "requests": shared["requests"],
        "remaining": quota_state.remaining(shared),
        "scope": "application-wide across every job",
        # True when the shared counter is reachable. A missing row for today is
        # the NORMAL state of a fresh quota day (no request sent yet) and must
        # not read as "unavailable".
        "available": available,
    }
    return status


@router.get("/cover-import/quota")
async def quota_status(_: AdminUser):
    """Today's **shared** Google Books usage across every job.

    Reads `cover_import_quota_daily` (the application-wide counter) plus the
    per-job `cover_import_quota_usage` rows, so daily usage can be audited and
    explained. Returns `available: false` before migration 010 is applied,
    instead of failing the dashboard.
    """
    from app.services.cover_import import quota_state
    from app.services.cover_import.store import StoreError

    store = get_manager().store
    day = quota_state.quota_date()
    try:
        row = await store.get_quota_daily(day=day)
        usage = await store.get_quota_usage(day=day, limit=100)
    except StoreError as exc:
        text = str(exc)
        if "cover_import_quota" in text or "PGRST202" in text or "PGRST205" in text:
            return {
                "available": False,
                "day": day,
                "detail": (
                    "Run supabase/migrations/010_shared_google_quota.sql — the shared "
                    "quota counter does not exist yet."
                ),
            }
        raise _store_error(exc) from exc

    state = quota_state.state_from_day_row(row)
    return {
        "available": True,
        "day": state["counted_on"],
        "limit": state["limit"],
        "requests": state["requests"],
        "remaining": quota_state.remaining(state),
        "exhausted": quota_state.exhausted(state),
        "cool_down_seconds": quota_state.cooled_down(state),
        "exhausted_at": state.get("exhausted_at"),
        "scope": (
            "Shared by every cover-import job. Counts only requests this "
            "application sends — it cannot see other clients of the same "
            "Google Cloud project, so 900 application requests does not "
            "guarantee staying under a 1,000 project-wide quota."
        ),
        "by_job": [
            {
                "job_id": str(u.get("job_id")) if u.get("job_id") else None,
                "requests": u.get("requests"),
                "method": u.get("method"),
                "created_at": u.get("created_at"),
            }
            for u in usage
        ],
    }


class ManualCoverIn(BaseModel):
    """Manual cover upload — the final fallback (admin-supplied image)."""

    item_id: Optional[str] = None
    code: str = Field(min_length=1, max_length=40)
    isbn: str = Field(min_length=10, max_length=20)
    note: Optional[str] = Field(default=None, max_length=300)


@router.post("/cover-import/manual-cover")
async def manual_cover(
    user: AdminUser,
    file: Annotated[UploadFile, File()],
    code: Annotated[str, Form()],
    isbn: Annotated[str, Form()],
    item_id: Annotated[str, Form()] = "",
    note: Annotated[str, Form()] = "",
):
    """Upload a cover by hand for one book, after validating it like any other.

    The image is validated (format/size/shape/not blank), stored in the existing
    `book-covers` bucket as `{CODE}_{ISBN}_manual.jpg`, read back, and only then
    written to `books` — the same three cover columns, by stock CODE.
    """
    from app.services.cover_import.manual import ManualCoverError, apply_manual_cover

    raw = await file.read()
    try:
        return await apply_manual_cover(
            get_manager().store,
            code=code,
            isbn=isbn,
            data=raw,
            filename=file.filename or "",
            note=note or None,
            item_id=item_id or None,
            actor=user,
        )
    except ManualCoverError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except StoreError as exc:
        raise _store_error(exc) from exc


@router.get("/cover-import/config")
def cover_config(_: AdminUser):
    """What the dashboard shows before a run starts."""
    return {
        "batch_size": settings.amazon_batch_size,
        "request_delay_seconds": settings.amazon_request_delay,
        "max_attempts": settings.amazon_max_attempts,
        "block_cooldown_minutes": settings.amazon_block_cooldown_minutes,
        "google_assist": settings.amazon_google_assist,
        "google_assisted_auto_approve": settings.amazon_allow_google_assisted,
        "reuse_search_cache": settings.amazon_reuse_search_cache,
        "statuses": list(statuses.ALL_STATUSES),
    }



@router.post("/cover-import/jobs")
async def create_job(
    user: AdminUser,
    file: Annotated[UploadFile, File()],
    label: Annotated[str, Form()] = "",
    batch_size: Annotated[int, Form()] = 0,
    request_delay: Annotated[float, Form()] = 0,
    google_request_cap: Annotated[int, Form()] = 0,
    amazon_request_cap: Annotated[int, Form()] = 0,
    only_missing_amazon: Annotated[bool, Form()] = True,
    skipped_domains: Annotated[str, Form()] = "",
):
    """Parse the uploaded stock sheet and store it as a *preview* job.

    `only_missing_amazon` skips books that already hold a cover taken from the
    marketplace (`cover_source = 'amazon-isbn'`), so an update run spends its
    requests on the rows that still need one. It is decided per row at
    processing time, never by editing the file.
    """
    raw = await file.read()
    try:
        sheet = parse_upload(file.filename or "", raw)
    except SheetError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not sheet.valid_headers:
        raise HTTPException(
            status_code=400,
            detail=(
                "The file's headers do not match the stock sheet. Missing: "
                + ", ".join(sheet.missing_headers)
            ),
        )
    params = {
        "batch_size": batch_size or settings.amazon_batch_size,
        "request_delay": request_delay or settings.amazon_request_delay,
        # Optional hard cap on Google requests for THIS job, on top of the
        # application-wide daily budget. 0/absent means "no per-job cap".
        "google_request_cap": int(google_request_cap) if google_request_cap else None,
        # Optional hard cap on Amazon requests for THIS job. 0/absent = no cap.
        "amazon_request_cap": int(amazon_request_cap) if amazon_request_cap else None,
        "only_missing_amazon": bool(only_missing_amazon),
        "skipped_domains": [d.strip() for d in skipped_domains.split(",") if d.strip()],
        "google_assist": settings.amazon_google_assist,
        "upload_bytes": len(raw),
        "skipped_blank": sheet.skipped_blank,
        "truncated": sheet.truncated,
        "extra_headers": sheet.extra_headers,
    }
    try:
        return await get_manager().create_job(
            sheet, filename=file.filename, label=label, params=params, actor=user
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except StoreError as exc:
        raise _store_error(exc) from exc


@router.get("/cover-import/jobs")
async def list_jobs(_: AdminUser, limit: int = Query(25, ge=1, le=100)):
    try:
        return {"jobs": await get_manager().list_jobs(limit)}
    except StoreError as exc:
        raise _store_error(exc) from exc


@router.get("/cover-import/jobs/{job_id}")
async def get_job(job_id: str, _: AdminUser):
    """Live progress: counters for every status (polled by the dashboard)."""
    try:
        return await get_manager().get_job(job_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="Job not found") from None
    except StoreError as exc:
        raise _store_error(exc) from exc


@router.post("/cover-import/jobs/{job_id}/start")
async def start_job(job_id: str, _: AdminUser, resume: bool = False):
    try:
        return await get_manager().start(job_id, resume=resume)
    except LookupError:
        raise HTTPException(status_code=404, detail="Job not found") from None
    except JobConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except StoreError as exc:
        raise _store_error(exc) from exc


@router.post("/cover-import/jobs/{job_id}/pause")
async def pause_job(job_id: str, _: AdminUser):
    try:
        return await get_manager().pause(job_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="Job not found") from None
    except JobConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/cover-import/jobs/{job_id}/cancel")
async def cancel_job(job_id: str, _: AdminUser):
    try:
        return await get_manager().cancel(job_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="Job not found") from None


@router.get("/cover-import/jobs/{job_id}/items")
async def list_items(
    job_id: str,
    _: AdminUser,
    status: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    limit: int = Query(24, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    try:
        return await get_manager().list_items(job_id, status=status, q=q, limit=limit, offset=offset)
    except StoreError as exc:
        raise _store_error(exc) from exc


@router.get("/cover-import/items/{item_id}")
async def get_item(item_id: str, _: AdminUser):
    try:
        return await get_manager().get_item(item_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="Item not found") from None
    except StoreError as exc:
        raise _store_error(exc) from exc


class ReviewIn(BaseModel):
    action: str = Field(pattern="^(approve|reject|skip|retry)$")
    note: Optional[str] = Field(default=None, max_length=300)


@router.post("/cover-import/items/{item_id}/review")
async def review_item(item_id: str, body: ReviewIn, _: AdminUser):
    try:
        manager = get_manager()
        item = await manager.review(item_id, body.action, note=body.note)
        await manager.sync_counters(item["job_id"], last_line=item.get("line_number") or 0)
        return item
    except LookupError:
        raise HTTPException(status_code=404, detail="Item not found") from None
    except JobConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except StoreError as exc:
        raise _store_error(exc) from exc


@router.get("/cover-import/jobs/{job_id}/report.csv")
async def job_report(job_id: str, _: AdminUser):
    """The processing report (all items, original CSV order)."""
    try:
        manager = get_manager()
        await manager.get_job(job_id)
        items = await manager.store.select(
            ITEMS_TABLE, {"select": "*", "job_id": f"eq.{job_id}", "limit": str(MAX_ITEMS_EXPORT)}
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="Job not found") from None
    except StoreError as exc:
        raise _store_error(exc) from exc
    payload = build_report_csv(items)
    summary = summary_counts(items)
    logger.info("cover-import report %s: %s", job_id, summary)
    return Response(
        content=payload,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="cover-import-{job_id[:8]}.csv"',
            "X-Report-Summary": ", ".join(f"{k}={v}" for k, v in sorted(summary.items())),
        },
    )
