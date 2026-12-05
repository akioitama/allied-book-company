"""Fill in covers for catalogue books that have none (ISBN-verified only).

Reuses the project's own cover pipeline (`cover_pipeline.resolve_and_store`), so
each cover is fetched, validated (magic bytes / stub / minimum size), uploaded to
the `book-covers` bucket and written back to `books.cover_image_url` exactly like
every other cover in the catalogue.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.fill_missing_covers              # dry run
    .venv\\Scripts\\python.exe -m scripts.fill_missing_covers --apply      # real
    .venv\\Scripts\\python.exe -m scripts.fill_missing_covers --limit 20 --apply

Why not "first image from a web search":
  The Google `books/content?vid=ISBN...` endpoint answers HTTP 200 with a real
  cover for ISBNs that DO NOT EXIST. Verified here: two made-up ISBNs returned
  "The Civil War: A Constitutional Conflict" and a Portuguese "Manual do
  Chicanista". Using it blindly writes the wrong artwork onto a book, so this
  script relies only on providers that prove the ISBN.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402  (loads .env for the pipeline)

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
STATE = DOCS / ".fill-missing-covers-state.json"

# Only sources that can PROVE the ISBN are used. Deliberately excluded, each
# after being caught returning the wrong book during verification:
#   provider_google_content      - `books/content?vid=ISBN` serves a real cover
#                                  for ISBNs that do not exist (two made-up
#                                  ISBNs returned unrelated books).
#   provider_openlibrary_search  - fuzzy title search, no edition control: gave
#                                  "Analytical Skills for AI & Data Science" for
#                                  "Data and AI Skills".
#   provider_internet_archive    - title-only search: gave a 6th-edition scan for
#                                  the 8th edition.
#   provider_generated           - a drawn placeholder, not a real cover.
VERIFIED_PROVIDERS = (
    "provider_openlibrary_cover_id",
    "provider_openlibrary_isbn",
    "provider_google_api",
)


def load_state() -> dict[str, Any]:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except ValueError:
            return {}
    return {"filled": {}, "failed": {}, "skipped": {}}


def save_state(state: dict[str, Any]) -> None:
    STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")


async def fetch_candidates(limit: int | None) -> list[dict[str, Any]]:
    """Every book with no stored cover (read-only REST GET)."""
    import httpx

    from app.services.cover_pipeline import _base_url, _rest_headers

    rows: list[dict[str, Any]] = []
    offset = 0
    page = 1000
    async with httpx.AsyncClient(timeout=30) as client:
        while True:
            res = await client.get(
                f"{_base_url()}/rest/v1/books",
                params={
                    "select": "id,title,author,isbn,isbn13,cover_image_url,slug",
                    "or": "(cover_image_url.is.null)",
                    "order": "id",
                    "limit": str(page),
                    "offset": str(offset),
                },
                headers=_rest_headers(),
            )
            res.raise_for_status()
            batch = res.json()
            rows.extend(batch)
            if len(batch) < page or (limit is not None and len(rows) >= limit):
                break
            offset += len(batch)
    return rows[:limit] if limit is not None else rows


async def run(args: argparse.Namespace) -> None:
    import httpx

    import app.services.cover_pipeline as pipeline
    from app.services.cover_pipeline import ensure_bucket, resolve_and_store

    # Restrict the provider chain to ISBN-proving sources.
    pipeline.PROVIDERS = tuple(getattr(pipeline, n) for n in VERIFIED_PROVIDERS)
    print("providers:", ", ".join(VERIFIED_PROVIDERS))

    if args.isbn_only:
        # `fetch_cover_url` falls back to a title+author search when the ISBN
        # lookup finds nothing. That fallback ignores the edition, so it has
        # returned a 10th edition for an 11th-edition book and a 13th for an
        # 18th. With --isbn-only the lookup is ISBN-exact or nothing.
        from app.services import cover_service

        async def isbn_exact_cover(
            isbn: str | None, title: str, author: str
        ) -> str | None:
            if not isbn or not isbn.strip():
                return None
            async with httpx.AsyncClient(timeout=30) as client:
                payload = await cover_service._get_json(
                    client, {"q": f"isbn:{isbn.strip()}"}
                )
            if payload is None:
                return None
            items = payload.get("items") or []
            if not items:
                return None
            volume = (items[0] or {}).get("volumeInfo") or {}
            ids = {
                (i.get("identifier") or "")
                for i in (volume.get("industryIdentifiers") or [])
            }
            if isbn.strip() not in ids:
                return None          # not this book -> never use its artwork
            return cover_service._pick_image_url(volume.get("imageLinks"))

        cover_service.fetch_cover_url = isbn_exact_cover
        print("mode: ISBN-exact only (no edition-blind title fallback)")

    candidates = await fetch_candidates(args.limit or None)
    print(f"books with no cover: {len(candidates)}")

    state = load_state()
    handled = set(state.get("filled", {})) | set(state.get("skipped", {}))
    if not args.force:
        before = len(candidates)
        candidates = [c for c in candidates if str(c.get("id")) not in handled]
        if len(candidates) != before:
            print(f"  already handled, skipped: {before - len(candidates)}")

    if not candidates:
        print("nothing to do")
        return

    if not args.apply:
        for c in candidates[: args.preview]:
            isbn = c.get("isbn13") or c.get("isbn") or "(no isbn)"
            print(f"  [dry] {isbn:15s} {str(c.get('title'))[:60]}")
        print(f"\nwould attempt {len(candidates)} book(s); --apply to store covers.")
        return

    stats = {"filled": 0, "failed": 0}
    started = time.time()
    sem = asyncio.Semaphore(max(1, args.concurrency))
    lock = asyncio.Lock()

    async with httpx.AsyncClient(timeout=40) as client:
        await ensure_bucket(client)

        async def work(row: dict[str, Any]) -> None:
            async with sem:
                key = str(row.get("id"))
                label = f"{row.get('isbn13') or row.get('isbn') or '-':15s}" \
                        f" {str(row.get('title'))[:50]}"
                try:
                    url = await resolve_and_store(client, row)
                except Exception as exc:  # noqa: BLE001
                    async with lock:
                        state["failed"][key] = f"{type(exc).__name__}: {exc}"[:200]
                        stats["failed"] += 1
                    print(f"  ! {label}", flush=True)
                    return
                async with lock:
                    if url:
                        state["filled"][key] = {
                            "isbn": row.get("isbn13") or row.get("isbn"),
                            "title": row.get("title"),
                            "slug": row.get("slug"),
                            "cover_url": url,
                        }
                        stats["filled"] += 1
                    else:
                        state["failed"][key] = "no verified cover found"
                        stats["failed"] += 1
                print(f"  {'+' if url else '-'} {label}", flush=True)

        await asyncio.gather(*[work(r) for r in candidates])

    save_state(state)
    print("\n--- result ---")
    print(f"attempted: {len(candidates)}")
    print(f"filled:    {stats['filled']}")
    print(f"not found: {stats['failed']}")
    print(f"elapsed:   {time.time() - started:.0f}s")
    print(f"state:     {STATE}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="fetch + store covers")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--preview", type=int, default=15)
    parser.add_argument("--concurrency", type=int, default=5)
    parser.add_argument(
        "--isbn-only",
        action="store_true",
        help="use ISBN-exact matches only (no edition-blind title fallback)",
    )
    parser.add_argument(
        "--force", action="store_true", help="re-attempt books already tried"
    )
    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
