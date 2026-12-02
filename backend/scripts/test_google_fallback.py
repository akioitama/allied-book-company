"""Measure the Google Books fallback on ISBNs Amazon could not resolve — READ ONLY.

    python -m scripts.test_google_fallback --limit 40 --write docs/google-fallback-test.json

Selection: rows of the running job c7f96250 that Amazon did **not** resolve
(`Needs Manual Review` / `Not Found`), excluding rows whose marketplace is
amazon.co.uk. ISBNs are de-duplicated and spread across the available groups.

For each ISBN it calls Google Books once (`isbn:` query, configured API key),
and records: exact ISBN match, metadata comparison, cover-image availability,
edition conflicts — Google *and* what Amazon said earlier — and API errors.
It also estimates the daily quota needed for the remaining inventory.

It never downloads an image, never uploads, never writes to the database, and
never prints the API key.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import Counter
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402

JOB = "c7f96250-06e7-46b8-90f5-351f16cd278a"
UNRESOLVED = ("Needs Manual Review", "Not Found")


def _headers() -> dict[str, str]:
    return {
        "apikey": settings.supabase_service_role_key,
        "Authorization": f"Bearer {settings.supabase_service_role_key}",
    }


async def fetch_job_rows(client: httpx.AsyncClient) -> tuple[list[dict], int]:
    """Every unresolved row of the running job (paged). Returns (rows, job_total_rows)."""
    base = settings.supabase_url.rstrip("/")
    rows: list[dict] = []
    total = 0
    for status in UNRESOLVED:
        offset = 0
        while True:
            page = (
                await client.get(
                    f"{base}/rest/v1/amazon_isbn_items",
                    params={
                        "select": "code,isbn,title,author,publishers,year,binding,web_link,status,"
                        "review_reason,product_isbn",
                        "job_id": f"eq.{JOB}",
                        "status": f"eq.{status}",
                        "order": "line_number",
                        "limit": "1000",
                        "offset": str(offset),
                    },
                    headers=_headers(),
                )
            ).json()
            rows.extend(page)
            total += len(page)
            if len(page) < 1000:
                break
            offset += len(page)
    job = (
        await client.get(
            f"{base}/rest/v1/amazon_isbn_jobs",
            params={"select": "total", "id": f"eq.{JOB}"},
            headers=_headers(),
        )
    ).json()
    return rows, (job[0]["total"] if job else 0)


def select(rows: list[dict], limit: int) -> list[dict]:
    """De-duplicate by ISBN and spread the sample across both unresolved groups."""
    seen: set[str] = set()
    usable = []
    for row in rows:
        isbn = (row.get("isbn") or "").strip()
        if not isbn or isbn in seen:
            continue
        if "amazon.co.uk" in (row.get("web_link") or ""):
            continue  # a different marketplace problem, not an Amazon.com miss
        seen.add(isbn)
        usable.append(row)
    # interleave groups so the sample is representative, not one status block
    by_status = {s: [r for r in usable if r["status"] == s] for s in UNRESOLVED}
    picked: list[dict] = []
    while len(picked) < limit and any(by_status.values()):
        for status in UNRESOLVED:
            if by_status[status] and len(picked) < limit:
                picked.append(by_status[status].pop(0))
    return picked


def classify(book: dict, vol) -> tuple[str, str, bool]:
    """(outcome, reason, has_image) for one Google volume against one stock row."""
    from app.services.cover_import.matching import (
        InventoryBook,
        ProductListing,
        compare,
    )

    listing = ProductListing(
        title=vol.manuscript_title,
        author=vol.author_text,
        publisher=vol.publisher,
        year=vol.published_date,
        isbn13=vol.isbn13,
        isbn10=vol.isbn10,
    )
    verdict = compare(
        InventoryBook(
            title=book.get("title") or "",
            author=book.get("author") or "",
            publishers=book.get("publishers") or "",
            year=book.get("year") or "",
            binding=book.get("binding") or "",
            isbn=book.get("isbn") or "",
        ),
        listing,
    )
    has_image = bool(vol.image_candidates())
    if not verdict.isbn_ok:
        return "isbn_mismatch", "; ".join(verdict.reasons)[:160], has_image
    if not has_image:
        return "missing_cover", "ISBN verified but Google has no image", False
    if verdict.reasons:
        return "edition_conflict", "; ".join(verdict.reasons)[:160], has_image
    return "match", "", has_image



async def measure(books: list[dict]) -> dict:
    from app.services.cover_import.google_books import GoogleBooksClient, GoogleBooksUnavailable
    from app.services.cover_import.matching import title_similarity

    results: list[dict] = []
    errors = 0
    started = time.time()
    async with httpx.AsyncClient(timeout=40) as http:
        google = GoogleBooksClient(http)
        for n, book in enumerate(books, start=1):
            record = {
                "code": book.get("code"),
                "isbn": book.get("isbn"),
                "title": book.get("title"),
                "amazon_status": book.get("status"),
                "amazon_reason": (book.get("review_reason") or "")[:160],
                "google_volumes": 0,
                "google_title": "",
                "google_authors": "",
                "google_publisher": "",
                "google_date": "",
                "google_isbn": "",
                "cover_available": False,
                "cover_url": "",
                "outcome": "",
                "reason": "",
            }
            try:
                volumes = await google.by_isbn(book["isbn"])
            except GoogleBooksUnavailable as exc:
                errors += 1
                record["outcome"] = "api_error"
                record["reason"] = str(exc)[:160]
                results.append(record)
                print(f"  {n:2d}. {record['isbn']:14s} API ERROR: {record['reason']}")
                if google.quota_exhausted:
                    print("  stopping early: quota exhausted")
                    break
                continue

            record["google_volumes"] = len(volumes)
            exact = [v for v in volumes if (v.isbn13 == book["isbn"] or v.isbn10 == book["isbn"])]
            if not volumes:
                record["outcome"] = "not_in_google"
                record["reason"] = "Google Books has no volume for this ISBN"
            elif not exact:
                record["outcome"] = "isbn_mismatch"
                record["google_isbn"] = volumes[0].isbn13 or volumes[0].isbn10
                record["google_title"] = volumes[0].title
                record["reason"] = "Google returned a different ISBN"
            else:
                scored = sorted(
                    exact,
                    key=lambda v: title_similarity(book.get("title") or "", v.title),
                    reverse=True,
                )
                best = scored[0]
                record.update(
                    {
                        "google_title": best.title,
                        "google_authors": best.author_text,
                        "google_publisher": best.publisher,
                        "google_date": best.published_date,
                        "google_isbn": best.isbn13 or best.isbn10,
                        "cover_available": bool(best.image_candidates()),
                        "cover_url": (best.image_candidates() or [""])[0],
                    }
                )
                outcome, reason, _ = classify(book, best)
                record["outcome"] = outcome
                record["reason"] = reason
                if len(scored) > 1:
                    record["reason"] = (record["reason"] + "; several volumes for this ISBN").strip("; ")

            results.append(record)
            flag = {
                "match": "MATCH ",
                "missing_cover": "NOCOV ",
                "edition_conflict": "EDIFF ",
                "isbn_mismatch": "ISMIS ",
            }.get(record["outcome"], "----  ")
            print(
                f"  {n:2d}. {record['isbn']:14s} {flag}{(record['outcome'] or ''):18s} "
                f"{(record['title'] or '')[:24]:26s} -> {(record['google_title'] or '')[:26]}"
            )
    return {
        "job": JOB,
        "seconds": round(time.time() - started, 1),
        "results": results,
        "api_errors": errors,
    }


def summarise(payload: dict, job_total: int, unresolved_total: int) -> dict:
    results = payload["results"]
    tried = len(results)
    counts = Counter(r["outcome"] for r in results)
    matched = counts.get("match", 0)
    with_cover = sum(1 for r in results if r["cover_available"])
    rate = (matched / tried * 100) if tried else 0.0

    print("\n" + "=" * 72)
    print("GOOGLE BOOKS FALLBACK VERIFICATION")
    print("=" * 72)
    print(f"  job {JOB}: {job_total} rows, {unresolved_total} unresolved by Amazon (excluding .co.uk)")
    print(f"  ISBNs tested: {tried}   elapsed: {payload['seconds']}s   API errors: {payload['api_errors']}")
    print("\n  Outcomes")
    for key, label in (
        ("match", "Match: exact ISBN, metadata agrees, cover available"),
        ("edition_conflict", "Edition conflict: exact ISBN but material difference"),
        ("missing_cover", "Exact ISBN but no cover image"),
        ("isbn_mismatch", "Google returned a different ISBN"),
        ("not_in_google", "Not in Google Books"),
        ("api_error", "API error"),
    ):
        n = counts.get(key, 0)
        print(f"    {label:58s} {n:3d}")
    print(f"\n  Usable for automatic cover replacement: {matched}/{tried} = {rate:.1f}%")
    print(f"  Rows with a cover image link:            {with_cover}/{tried}")

    conflicts = [r for r in results if r["outcome"] == "edition_conflict"]
    if conflicts:
        print("\n  Edition conflicts (would go to manual review, never auto-applied):")
        for r in conflicts[:12]:
            print(f"    {r['isbn']}  {r['title'][:34]:36s} {r['reason'][:70]}")

    # quota estimate: one request per unresolved ISBN; retries add ~15% headroom
    est_requests = unresolved_total
    with_headroom = int(est_requests * 1.15)
    print("\n  Quota estimate for the remaining unresolved inventory")
    print(f"    unresolved ISBNs to try          : {est_requests}")
    print(f"    requests at 1 per ISBN           : {est_requests}")
    print(f"    with 15% retry/redirect headroom : {with_headroom}")
    print("    Google Books free tier is metered per day per project; if it is 1,000/day,")
    print(f"    that is ~{max(1, round(est_requests / 1000))} day(s) at 1,000 or "
          f"~{max(1, round(est_requests / 10000))} day(s) at 10,000 (check the project's quota page).")
    if rate:
        usable = int(unresolved_total * rate / 100)
        print(f"    expected automatic covers at this rate: ~{usable} ({rate:.0f}%)")

    summary = {
        "job": JOB,
        "job_rows": job_total,
        "unresolved_rows": unresolved_total,
        "tested": tried,
        "outcomes": dict(counts),
        "match_rate_percent": round(rate, 1),
        "rows_with_cover_image": with_cover,
        "api_errors": payload["api_errors"],
        "estimated_requests": est_requests,
        "estimated_requests_with_headroom": with_headroom,
        "expected_auto_covers": int(unresolved_total * rate / 100) if rate else 0,
    }
    return summary


async def run(limit: int, write: str) -> int:
    if not settings.google_books_api_key:
        print("GOOGLE_BOOKS_API_KEY is not configured — nothing measured")
        return 2
    async with httpx.AsyncClient(timeout=60) as client:
        rows, job_total = await fetch_job_rows(client)
    books = select(rows, limit)
    unresolved = len(select(rows, 10_000))
    print(
        f"job {JOB}: {job_total} rows, {unresolved} unresolved by Amazon "
        f"(Needs Manual Review + Not Found, excluding amazon.co.uk)"
    )
    print(f"testing {len(books)} ISBNs against Google Books (one request each)\n")
    payload = await measure(books)
    summary = summarise(payload, job_total, unresolved)
    if write:
        Path(write).write_text(
            json.dumps({"summary": summary, **payload}, indent=2), encoding="utf-8"
        )
        print(f"\nwritten {write}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--write", default="")
    args = parser.parse_args()
    return asyncio.run(run(args.limit, args.write))


if __name__ == "__main__":
    sys.exit(main())
