"""Safety proof: no Amazon-automation cover was replaced by this task.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.audit_client_cover_safety

Read-only. Re-checks, against live production, that for every book the Amazon
cover automation successfully applied:

* `books.cover_image_url` is still exactly the cover that automation uploaded;
* `cover_image_url` never points at a `_client` object created by this task.

It also confirms that every book this task changed now carries a `_client`
cover and did not previously hold an Amazon-automation cover.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import Store

ROOT = Path(__file__).resolve().parents[2]
EXCLUSIONS = ROOT / "docs" / ".amazon-cover-exclusions.json"
STATE = ROOT / "docs" / ".client-cover-apply-state.json"
OUT = ROOT / "docs" / ".client-cover-safety.json"


async def main() -> int:
    exclusions = json.loads(EXCLUSIONS.read_text(encoding="utf-8"))
    confirmed = exclusions.get("confirmed", [])
    state = json.loads(STATE.read_text(encoding="utf-8"))
    applied = state.get("applied", {})
    excluded_ids = {c["book_id"] for c in confirmed}

    changed: list[dict] = []
    headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}
    async with httpx.AsyncClient(timeout=60, headers=headers) as api:
        store = Store(api)
        for item in confirmed:
            live = await store.get_live_cover(item["book_id"])
            current = (live or {}).get("cover_image_url") or ""
            changed.append(
                {
                    "isbn": item.get("book_isbn") or item.get("isbn"),
                    "title": item.get("book_title") or item.get("title"),
                    "code": item.get("code"),
                    "job_id": item.get("job_id"),
                    "automation_cover": item.get("new_cover_url"),
                    "live_cover": current,
                    "intact": current == (item.get("new_cover_url") or ""),
                    "points_at_client_object": "_client" in current,
                }
            )

    overlap = excluded_ids & {e["book_id"] for e in applied.values()}
    payload = {
        "amazon_excluded_books": len(excluded_ids),
        "excluded_records_checked": len(changed),
        "excluded_records_intact": sum(1 for c in changed if c["intact"]),
        "excluded_records_pointing_at_client_cover": sum(
            1 for c in changed if c["points_at_client_object"]
        ),
        "applied_books": len(applied),
        "applied_books_that_were_amazon_excluded": len(overlap),
        "applied_books_with_client_cover": sum(
            1 for e in applied.values() if "_client" in (e.get("cover_url") or "")
        ),
        "details": changed,
    }
    OUT.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"Amazon automation books excluded       : {payload['amazon_excluded_books']}")
    print(f"Excluded records re-checked            : {payload['excluded_records_checked']}")
    print(f"  still carrying the automation cover  : {payload['excluded_records_intact']}")
    print(f"  pointing at a _client cover (bad)    : {payload['excluded_records_pointing_at_client_cover']}")
    print(f"Books changed by this task             : {payload['applied_books']}")
    print(f"  that were Amazon-excluded (bad)      : {payload['applied_books_that_were_amazon_excluded']}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
