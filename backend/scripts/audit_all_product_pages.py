"""Full-catalogue product-page audit against a base URL (local or production).

Loads every active book slug from production Supabase, requests each product
page, and reports the status distribution plus every failure.

    .venv\\Scripts\\python.exe -m scripts.audit_all_product_pages --base http://localhost:3000
    .venv\\Scripts\\python.exe -m scripts.audit_all_product_pages --base https://www.alliedbook.com
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app.services.cover_import.store import Store  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


async def load_slugs() -> list[dict]:
    async with httpx.AsyncClient(
        timeout=120, headers={"User-Agent": "AlliedBookCoAudit/1.0"}
    ) as client:
        store = Store(client)
        rows, off = [], 0
        while True:
            page = await store.select(
                "books",
                {
                    "select": "id,slug,title,is_active",
                    "order": "id",
                    "limit": "1000",
                    "offset": str(off),
                },
            )
            rows += page
            if len(page) < 1000:
                break
            off += len(page)
        return rows


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, help="e.g. http://localhost:3000")
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--label", default="audit")
    args = parser.parse_args()

    books = await load_slugs()
    active = [b for b in books if b["is_active"]]
    print(f"books: {len(books)}  active: {len(active)}")

    results: list[dict] = []
    sem = asyncio.Semaphore(args.concurrency)
    started = time.time()

    async with httpx.AsyncClient(
        timeout=120, follow_redirects=True,
        headers={"User-Agent": "AlliedBookCoAudit/1.0"},
    ) as client:

        async def one(book: dict) -> None:
            url = f"{args.base.rstrip('/')}/shop/{book['slug']}"
            async with sem:
                try:
                    res = await client.get(url)
                    body = res.text
                    results.append(
                        {
                            "status": res.status_code,
                            "slug": book["slug"],
                            "title": book["title"],
                            "error_page": "temporary problem on our side" in body,
                            "has_title": "font-display" in body and "<h1" in body,
                            "bytes": len(body),
                        }
                    )
                except Exception as exc:  # noqa: BLE001
                    results.append(
                        {
                            "status": -1,
                            "slug": book["slug"],
                            "title": book["title"],
                            "error_page": False,
                            "has_title": False,
                            "bytes": 0,
                            "exception": f"{type(exc).__name__}: {exc}",
                        }
                    )
                done = len(results)
                if done % 250 == 0:
                    print(f"   ... {done}/{len(active)}")

        await asyncio.gather(*(one(b) for b in active))

    elapsed = time.time() - started
    by_status: dict[int, int] = {}
    for r in results:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1

    print("\n== results ==")
    print(f"   tested        : {len(results)}")
    print(f"   elapsed       : {elapsed:.0f}s")
    for status, n in sorted(by_status.items()):
        print(f"   status {status:>4}  : {n}")

    failures = [r for r in results if r["status"] != 200]
    error_pages = [r for r in results if r["status"] == 200 and r["error_page"]]
    print(f"   non-200        : {len(failures)}")
    print(f"   200-but-error  : {len(error_pages)}")

    out = ROOT / "docs" / f"product-page-audit-{args.label}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(
            fh, fieldnames=["status", "slug", "title", "error_page", "has_title", "bytes"]
        )
        w.writeheader()
        for r in results:
            w.writerow({k: r.get(k, "") for k in w.fieldnames})
    print(f"   csv           : {out}")

    if failures:
        print("\n   first 20 failures:")
        for r in failures[:20]:
            print(f"     {r['status']}  {r['slug']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
