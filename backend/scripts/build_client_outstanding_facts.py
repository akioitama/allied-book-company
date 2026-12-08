"""Gather client-facing facts for every photograph that was not applied.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.build_client_outstanding_facts

Read-only. Produces `docs/.client-outstanding-facts.json`: for each of the 98
photographs the OCR text, geometry, matched/proposed record, current live cover
and source. Used to write the client report; no production writes.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import Store

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
OUTSTANDING = DOCS / ".client-image-outstanding.json"
EXCLUSIONS = DOCS / ".amazon-cover-exclusions.json"
OUT = DOCS / ".client-outstanding-facts.json"


async def fetch(client: Store, book_id: str | None) -> dict[str, Any] | None:
    if not book_id:
        return None
    return await client.select_one(
        "books",
        {
            "select": "id,title,author,isbn,isbn13,cover_image_url,cover_source,metadata",
            "id": f"eq.{book_id}",
        },
    )


async def main() -> int:
    rows = json.loads(OUTSTANDING.read_text(encoding="utf-8"))["rows"]
    excluded: set[str] = set()
    if EXCLUSIONS.exists():
        excluded = {
            c["book_id"]
            for c in json.loads(EXCLUSIONS.read_text(encoding="utf-8")).get("confirmed", [])
            if c.get("book_id")
        }

    # Every photograph that was not itself applied, including the redundant
    # duplicates (kept separate: they are photos, not books needing a cover).
    pending = [r for r in rows if r["outcome"] != "applied"]
    headers = {"User-Agent": "AlliedBookCoCoverAudit/1.0 (read-only)"}
    facts: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=120, headers=headers) as http:
        store = Store(http)
        for row in pending:
            proposed = row["proposed_book"] or {}
            live = await fetch(store, proposed.get("book_id"))
            meta = (live or {}).get("metadata") or {}
            facts.append({
                "file": row["file"],
                "outcome": row["outcome"],
                "confidence": row["confidence"],
                "reason": row["reason"],
                "ocr": row["ocr"],
                "geometry": row["geometry"],
                "proposed": proposed,
                "live": {
                    "book_id": (live or {}).get("id"),
                    "title": (live or {}).get("title"),
                    "author": (live or {}).get("author"),
                    "isbn": (live or {}).get("isbn13") or (live or {}).get("isbn"),
                    "code": meta.get("code"),
                    "publisher": meta.get("publisher_name"),
                    "cover_source": (live or {}).get("cover_source"),
                    "has_cover": bool((live or {}).get("cover_image_url")),
                    "amazon_protected": proposed.get("book_id") in excluded,
                } if live else None,
            })

    # A photograph is "already covered" when its book already holds a client cover
    # applied from a different photograph in this batch.
    covered_elsewhere = [
        f for f in facts
        if (f["live"] or {}).get("cover_source") == "client-image"
    ]
    OUT.write_text(json.dumps({
        "count": len(facts),
        "already_client_covered": len(covered_elsewhere),
        "facts": facts,
    }, indent=1, ensure_ascii=False), encoding="utf-8")

    print(f"photographs not applied        : {len(facts)}")
    print(f"  of which book already covered: {len(covered_elsewhere)}")
    print(f"  genuinely needing a cover    : {len(facts) - len(covered_elsewhere)}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

