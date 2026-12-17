"""Snapshot every catalogue row's non-cover fields (read-only, for before/after).

    cd backend
    .venv\\Scripts\\python.exe -m scripts._snapshot_catalogue_columns before

Writes `docs/.catalogue-snapshot-<label>.json`: title, author, ISBNs, slug,
price, stock, format, publish year and metadata — everything a book record
carries except the three cover columns. Comparing two snapshots proves that a
cover run changed nothing but covers.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.core.config import settings

ROOT = Path(__file__).resolve().parents[2]
COLUMNS = (
    "id,slug,title,author,isbn,isbn13,publish_year,price_cents,stock,format,"
    "description,metadata"
)


async def main(label: str) -> int:
    base = settings.supabase_url.rstrip("/")
    headers = {
        "apikey": settings.supabase_service_role_key,
        "Authorization": f"Bearer {settings.supabase_service_role_key}",
    }
    rows: list[dict] = []
    offset = 0
    async with httpx.AsyncClient(timeout=120) as client:
        while True:
            res = await client.get(
                f"{base}/rest/v1/books",
                params={
                    "select": COLUMNS,
                    "order": "id",
                    "limit": "1000",
                    "offset": str(offset),
                },
                headers=headers,
            )
            if res.status_code >= 400:
                print(f"GET books -> {res.status_code}: {res.text[:300]}")
                return 1
            batch = res.json() or []
            rows.extend(batch)
            if len(batch) < 1000:
                break
            offset += len(batch)
    out = ROOT / "docs" / f".catalogue-snapshot-{label}.json"
    out.write_text(json.dumps(rows, indent=0, ensure_ascii=False), encoding="utf-8")
    print(f"{len(rows)} rows -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "snapshot")))
