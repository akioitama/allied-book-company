"""Look up candidate catalogue records for the outstanding photos (read-only).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.probe_outstanding_subjects

For each outstanding photo the OCR text is searched against the live catalogue so
the report can say whether the book shown is present (with its ISBN/CODE) or
genuinely absent. Prints matches only; writes nothing.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import Store

ROOT = Path(__file__).resolve().parents[2]
OUTSTANDING = ROOT / "docs" / ".client-image-outstanding.json"

# Deliberately chosen search phrases taken only from what the OCR actually reads.
QUERIES = {
    "8.47.15 PM (2)": ["QUICK REVIEW SERIES BDS 2ND YEAR", "QUICK REVIEW BDS 2ND YEAR"],
    "8.47.18 PM": ["QUICK REVIEW SERIES BDS 4TH YEAR", "QUICK REVIEW BDS 4TH YEAR VOLUME 2"],
    "8.47.23 PM": ["ENDODONTICS PRINCIPLES AND PRACTICE SHENOY", "ENDODONTICS PRINCIPLES PRACTICE"],
    "8.47.29 PM (2)": ["QUICK REVIEW SERIES BDS 1ST YEAR", "QUICK REVIEW BDS 1ST YEAR"],
    "8.47.59 PM": ["CRYPTOGRAPHY AND NETWORK SECURITY"],
    "8.48.13 PM (1)": ["PRINCIPLES OF SIGNAL PROCESSING AND LINEAR SYSTEMS", "SIGNAL PROCESSING LINEAR SYSTEMS"],
    "8.47.34 PM (1)": ["QUANTITY SURVEYING", "SURVEYING CIVIL"],
    "8.47.47 PM (1)": ["PRINCIPLES OF LINEAR SYSTEMS AND SIGNALS"],
    "8.47.57 PM (1)": ["FUNDAMENTALS OF DATABASE SYSTEMS", "DATA BASE SYSTEMS"],
}


async def search(client: Store, phrase: str) -> list[dict]:
    """Catalogue rows whose title contains every significant word of `phrase`."""
    words = [w for w in re.findall(r"[A-Z]+", phrase) if len(w) > 2]
    if not words:
        return []
    rows = await client.select(
        "books",
        {
            "select": "id,title,author,isbn,isbn13,cover_source,metadata",
            "title": f"ilike.*{words[0]}*",
            "limit": "60",
        },
    )
    wanted = set(words)
    hits = []
    for row in rows:
        title = str(row.get("title") or "").upper()
        if all(word in title for word in wanted):
            hits.append(row)
    return hits


async def main() -> int:
    rows = json.loads(OUTSTANDING.read_text(encoding="utf-8"))["rows"]
    targets = {
        r["file"]: r for r in rows if r["outcome"] in ("withheld_wrong_book", "not_in_catalogue")
    }
    headers = {"User-Agent": "AlliedBookCoCoverAudit/1.0 (read-only)"}
    async with httpx.AsyncClient(timeout=120, headers=headers) as http:
        store = Store(http)
        for key, phrases in QUERIES.items():
            name = next((f for f in targets if key in f), None)
            if not name:
                continue
            print(f"\n=== {name[-24:]}")
            for phrase in phrases:
                hits = await search(store, phrase)
                if not hits:
                    print(f"  '{phrase}' -> no catalogue row")
                    continue
                for row in hits[:5]:
                    meta = row.get("metadata") or {}
                    print(
                        f"  '{phrase}' -> {meta.get('code') or '—':7s} "
                        f"{row.get('isbn13') or row.get('isbn') or '—':14s} "
                        f"[{row.get('cover_source') or 'none':14s}] {str(row.get('title'))[:62]}"
                    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
