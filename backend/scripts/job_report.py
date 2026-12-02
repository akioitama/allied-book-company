"""Read-only job reporting — the admin review list and the post-run final report.

    python -m scripts.job_report c7f96250 --review-list review.csv
    python -m scripts.job_report c7f96250 --final-report final.csv --status

`--review-list` writes a CSV of every row left for a human (Needs Manual Review,
Failed, Not Found) with the source, the reason and both cover URLs, ready to
work through in the dashboard.

`--final-report` writes the standard processing report for the whole job, once it
has finished. Both only read job items and never touch `books`.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import io
import re
import sys
from collections import Counter
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.services.cover_import.report import build_report_csv, report_group, source_label  # noqa: E402

REVIEW_STATUSES = ("Needs Manual Review", "Failed", "Not Found")


def _headers() -> dict[str, str]:
    return {
        "apikey": settings.supabase_service_role_key,
        "Authorization": f"Bearer {settings.supabase_service_role_key}",
    }


async def fetch_items(client: httpx.AsyncClient, job_id: str) -> tuple[list[dict], str]:
    """Every item of a job, paged. Returns (items, error)."""
    items: list[dict] = []
    offset = 0
    while True:
        data, error = await _get_json(
            client,
            "/rest/v1/amazon_isbn_items",
            {
                "select": "*",
                "job_id": f"eq.{job_id}",
                "order": "line_number",
                "limit": "1000",
                "offset": str(offset),
            },
        )
        if error:
            return items, error
        page = data if isinstance(data, list) else []
        items.extend(page)
        if len(page) < 1000:
            break
        offset += len(page)
    return items, ""


async def _get_json(
    client: httpx.AsyncClient, path: str, params: dict[str, str]
) -> tuple[object | None, str]:
    """GET a PostgREST resource. Returns (json, error) — never raises on HTTP 4xx/5xx."""
    base = settings.supabase_url.rstrip("/")
    try:
        res = await client.get(f"{base}{path}", params=params, headers=_headers())
    except httpx.HTTPError as exc:
        return None, f"network error: {exc.__class__.__name__}"
    if res.status_code >= 400:
        detail = res.text[:200]
        try:
            body = res.json()
            if isinstance(body, dict) and body.get("message"):
                detail = f"{body.get('code', res.status_code)}: {body['message']}"
        except ValueError:
            pass
        return None, f"HTTP {res.status_code} — {detail}"
    try:
        return res.json(), ""
    except ValueError:
        return None, f"non-JSON response (HTTP {res.status_code})"


async def resolve_job_id(client: httpx.AsyncClient, job_ref: str) -> tuple[str, str]:
    """Accept a full uuid or a unique leading fragment (e.g. `c7f96250`).

    PostgREST rejects a non-uuid value with HTTP 400 `22P02`, so a fragment is
    matched with `like` instead of `eq`. Returns (job_id, error).
    """
    ref = (job_ref or "").strip().lower()
    if not ref:
        return "", "no job reference given"
    if re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", ref):
        data, error = await _get_json(
            client, "/rest/v1/amazon_isbn_jobs", {"select": "id", "id": f"eq.{ref}"}
        )
        rows = data if isinstance(data, list) else []
        return (rows[0]["id"], "") if rows else ("", f"no job with id {ref}")
    if not re.fullmatch(r"[0-9a-f]{4,32}", ref):
        return "", f"{job_ref!r} is not a job id or id fragment"
    # The id column is a uuid, so a text `like` is rejected by Postgres
    # (42883). A fragment is matched as the uuid range it stands for:
    #   c7f96250*  ==  c7f96250-0000-…  ≤  id  <  c7f96251-0000-…
    if len(ref) != 8:
        return "", f"{job_ref!r} is not a valid job id (use the 8-character prefix)"
    # c7f96250-0000-0000-0000-000000000000  ..  c7f96251-0000-…
    low = f"{ref}-0000-0000-0000-000000000000"
    high = f"{int(ref, 16) + 1:08x}-0000-0000-0000-000000000000"
    data, error = await _get_json(
        client,
        "/rest/v1/amazon_isbn_jobs",
        {
            "select": "id",
            "and": f"(id.gte.{low},id.lt.{high})",
            "order": "created_at.desc",
            "limit": "5",
        },
    )
    if error:
        return "", error
    rows = data if isinstance(data, list) else []
    if not rows:
        return "", f"no job starts with {ref!r}"
    if len(rows) > 1:
        matches = ", ".join(r["id"] for r in rows)
        return "", f"{ref!r} matches several jobs ({matches}) — give more characters"
    return rows[0]["id"], ""


async def job_status(client: httpx.AsyncClient, job_id: str) -> tuple[dict, str]:
    """The job row. Returns (row, error) instead of indexing a possibly-error body."""
    data, error = await _get_json(
        client, "/rest/v1/amazon_isbn_jobs", {"select": "*", "id": f"eq.{job_id}"}
    )
    if error:
        return {}, error
    if not isinstance(data, list):
        return {}, f"unexpected response from the jobs table: {type(data).__name__}"
    return (data[0], "") if data else ({}, f"job {job_id} not found")


def review_csv(items: list[dict]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(
        [
            "CODE", "ISBN", "TITLE", "AUTHOR", "STATUS", "SOURCE", "REASON",
            "RETRIEVED TITLE", "RETRIEVED ISBN", "CURRENT COVER", "CANDIDATE COVER",
            "RETRIEVED IMAGE URL", "PRODUCT URL",
        ]
    )
    for item in items:
        if item.get("status") not in REVIEW_STATUSES:
            continue
        writer.writerow(
            [
                item.get("code") or "",
                item.get("isbn") or "",
                item.get("title") or "",
                item.get("author") or "",
                item.get("status") or "",
                source_label(item),
                (item.get("review_reason") or item.get("error_message") or "")[:300],
                item.get("product_title") or "",
                item.get("product_isbn") or "",
                item.get("previous_cover_url") or "",
                item.get("new_cover_url") or "",
                item.get("product_image_url") or "",
                item.get("product_url") or "",
            ]
        )
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")


async def main(args) -> int:
    async with httpx.AsyncClient(timeout=90) as client:
        job_id, error = await resolve_job_id(client, args.job)
        if error:
            print(f"job {args.job!r}: {error}")
            return 2
        job, error = await job_status(client, job_id)
        if error:
            print(f"job {args.job!r}: {error}")
            return 2
        items, error = await fetch_items(client, job_id)
        if error:
            print(f"job {args.job!r}: could not read items — {error}")
            return 2

    counts = Counter(i.get("status") for i in items)
    groups = Counter(report_group(i)[1] for i in items)
    done = sum(counts[s] for s in ("Database Updated", "Needs Manual Review", "Not Found", "Failed", "Skipped"))
    print(f"job {job_id[:8]}  status={job.get('status')}  rows={len(items)}")
    print(f"  progress: {done}/{len(items)} handled  (job counter: processed={job.get('processed')}, "
          f"cursor_line={job.get('cursor_line')}, updated_at={job.get('updated_at')})")
    print("  statuses:", dict(counts))
    print("  report groups:", dict(groups))

    if args.status:
        return 0
    if args.review_list:
        Path(args.review_list).write_bytes(review_csv(items))
        pending = sum(counts[s] for s in REVIEW_STATUSES)
        print(f"  review list written: {args.review_list} ({pending} rows)")
    if args.final_report:
        if job.get("status") not in {"completed", "cancelled"}:
            print(f"  final report: job is still {job.get('status')} — writing a snapshot")
        Path(args.final_report).write_bytes(build_report_csv(items))
        print(f"  final report written: {args.final_report}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("job")
    parser.add_argument("--review-list", default="")
    parser.add_argument("--final-report", default="")
    parser.add_argument("--status", action="store_true")
    sys.exit(asyncio.run(main(parser.parse_args())))
