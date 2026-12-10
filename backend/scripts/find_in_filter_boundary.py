"""Find the REAL failure boundary for `books?id=in.(...)` with the true select.

The static audit over-estimated: books at ~24,000 URL characters already fail
in production. This measures the boundary precisely with LIST_COLUMNS (the
select the product page actually requests) and the Supabase JS encoding rules.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app.core.config import settings  # noqa: E402

LIST_COLUMNS = (
    "id,slug,title,author,price_cents,cover_image_url,category_id,subject,"
    "sub_subject,stock,is_featured,waypoint_order,isbn,isbn13,discount_percent,"
    "is_new,is_bestseller,published_at,publish_year,created_at,format,metadata"
)
UUID = "741af8f1-07d9-45fe-9c71-b8ada6a59abf"


async def main() -> int:
    base = settings.supabase_url.rstrip("/")
    key = settings.supabase_service_role_key
    headers = {"apikey": key, "Authorization": f"Bearer {key}"}

    async with httpx.AsyncClient(timeout=120, headers=headers) as c:
        lo, hi = 500, 800
        while lo + 1 < hi:
            mid = (lo + hi) // 2
            r = await c.get(
                f"{base}/rest/v1/books",
                params={"select": LIST_COLUMNS, "id": f"in.({','.join([UUID] * mid)})"},
            )
            if r.status_code >= 400:
                hi = mid
            else:
                lo = mid
        for n in (lo, hi):
            r = await c.get(
                f"{base}/rest/v1/books",
                params={"select": LIST_COLUMNS, "id": f"in.({','.join([UUID] * n)})"},
            )
            u = str(r.request.url)
            print(f"n={n:>4}  url_len={len(u):>6}  status={r.status_code}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
