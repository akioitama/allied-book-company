"""Read-only: confirm exactly how many rows match this title (duplicate check)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app.services.cover_import.store import Store  # noqa: E402

TITLE = (
    "EVOLUTION OF TOWN PLANNING IN PAKISTAN WITH A SPECIFIC REFERENCE "
    "TO PUNJAB PROVINCE"
)


async def main() -> int:
    async with httpx.AsyncClient(
        timeout=90, headers={"User-Agent": "AlliedBookCoCoverAudit/1.0"}
    ) as client:
        store = Store(client)

        probes = (
            ("title = exact", {"title": f"eq.{TITLE}"}),
            ("title ~ TOWN PLANNING IN PAKISTAN",
             {"title": "ilike.*TOWN PLANNING IN PAKISTAN*"}),
            ("isbn 9789695470213",
             {"or": "(isbn.eq.9789695470213,isbn13.eq.9789695470213)"}),
            ("sku G6612", {"metadata->>sku": "eq.G6612"}),
        )
        for label, params in probes:
            rows = await store.select(
                "books",
                {"select": "id,slug,title,isbn,cover_image_url,cover_source", **params},
            )
            print(f"{label:36s}: {len(rows)} row(s)")
            for r in rows:
                print(f"    id           : {r['id']}")
                print(f"    title        : {r['title']}")
                print(f"    isbn         : {r['isbn']}")
                print(f"    cover_source : {r['cover_source']}")
                print(f"    cover        : {r['cover_image_url']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
