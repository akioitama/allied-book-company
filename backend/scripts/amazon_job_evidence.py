"""Read-only dump of the Amazon cover-import job history (Step 2 evidence).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.amazon_job_evidence --out ..\\docs\\.amazon-jobs.json

Lists every row of `amazon_isbn_jobs` (id, label, params, status, counters and
timestamps) plus, per job, the status counts of `amazon_isbn_items`. It also
lists the distinct `cover_source` values and their counts in `books`, so the
evidence can be tied to what production actually holds.

Never writes to `books`, storage or the job tables.
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import Store

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "docs" / ".amazon-jobs.json"


async def paged(store: Store, table: str, params: dict[str, str], page: int = 1000) -> list[dict]:
    rows: list[dict[str, Any]] = []
    offset = 0
    while True:
        batch = await store.select(
            table, {**params, "limit": str(page), "offset": str(offset)}
        )
        rows.extend(batch)
        if len(batch) < page:
            break
        offset += len(batch)
    return rows


async def main(args: argparse.Namespace) -> int:
    async with httpx.AsyncClient(timeout=90) as client:
        store = Store(client)
        jobs = await paged(store, "amazon_isbn_jobs", {"select": "*", "order": "created_at"})
        print(f"jobs: {len(jobs)}")
        per_job = []
        for job in jobs:
            items = await paged(
                store,
                "amazon_isbn_items",
                {
                    "select": (
                        "status,match_via,source_domain,verification,book_id,book_isbn,"
                        "isbn,new_cover_url,previous_cover_url,previous_cover_source,"
                        "product_asin,uploaded_path,processed_at,updated_at"
                    ),
                    "job_id": f"eq.{job['id']}",
                },
            )
            per_job.append(
                {
                    "id": job["id"],
                    "label": job.get("label"),
                    "status": job.get("status"),
                    "created_at": job.get("created_at"),
                    "updated_at": job.get("updated_at"),
                    "finished_at": job.get("finished_at"),
                    "total": job.get("total"),
                    "processed": job.get("processed"),
                    "cursor_line": job.get("cursor_line"),
                    "params": job.get("params"),
                    "items": len(items),
                    "status_counts": dict(collections.Counter(i.get("status") for i in items)),
                    "match_via_counts": dict(collections.Counter(i.get("match_via") for i in items)),
                    "domain_counts": dict(collections.Counter(i.get("source_domain") for i in items)),
                    "verification_counts": dict(
                        collections.Counter(i.get("verification") for i in items)
                    ),
                    "updated_at_range": [
                        min((i.get("updated_at") or "" for i in items), default=""),
                        max((i.get("updated_at") or "" for i in items), default=""),
                    ],
                }
            )
        sources = await paged(store, "books", {"select": "cover_source"})

    counts = collections.Counter((r.get("cover_source") or "(null)") for r in sources)
    payload = {
        "jobs": per_job,
        "books_cover_source_counts": dict(counts.most_common()),
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    for job in per_job:
        print(
            f"{job['id'][:8]}  {str(job['created_at'])[:19]}  {str(job['status']):10s} "
            f"items={job['items']:5d}  {job['label']}"
        )
        print(f"          statuses={job['status_counts']}")
        print(f"          match_via={job['match_via_counts']}")
        print(f"          domains={job['domain_counts']}  verification={job['verification_counts']}")
        print(f"          item updated_at range={job['updated_at_range']}  params={job['params']}")
    print("\nbooks.cover_source:", dict(counts.most_common()))
    print(f"written: {out}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    raise SystemExit(asyncio.run(main(parser.parse_args())))
