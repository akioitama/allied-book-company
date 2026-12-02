"""PHASE 2 — recover covers for imported books from Open Library.

Read-only against Amazon. Writes only `cover_image_url`, `cover_source` and
`cover_checked_at` (the same three columns the project's own `update_cover`
allows), and only for books whose cover is currently missing.

Why Open Library: the project ships no scraper for publisher/bookseller sites,
and Google Books is exhausted and off-limits for this task. Open Library is an
ISBN-keyed, ISBN-stated source already implemented in this codebase
(`app/services/cover_import/openlibrary.py`), so it is the only legitimate
cover source still usable.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.recover_covers_openlibrary --limit 20
    .venv\\Scripts\\python.exe -m scripts.recover_covers_openlibrary --apply

Validation mirrors the production pipeline:
  * the edition must STATE this exact ISBN (the ISBN lookup guarantees it);
  * only the edition's own `covers` ids are used (never work-level covers);
  * `?default=false` so a missing cover 404s instead of a blank 1x1 GIF;
  * `cover_pipeline.validate_image` must accept the bytes (magic bytes, stub
    rejection, minimum size), then the image must decode and be cover-shaped.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import io
import json
import sys
import time
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
from PIL import Image  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.services.cover_pipeline import (  # noqa: E402
    storage_object_url,
    validate_image,
)

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
STATE = DOCS / ".phase2-openlibrary-state.json"
OL_EDITION = "https://openlibrary.org/isbn/{isbn}.json"
OL_COVER = "https://covers.openlibrary.org/b/id/{cid}-L.jpg?default=false"
UA = "AlliedBookCoCoverRecovery/1.0 (https://www.alliedbook.com)"
BUCKET = "book-covers"


async def check_image(client: httpx.AsyncClient, url: str) -> tuple[bool, str, bytes]:
    res = await client.get(url, follow_redirects=True)
    if res.status_code != 200:
        return False, f"HTTP {res.status_code}", b""
    data = res.content
    ctype = validate_image(data, url)
    if not ctype:
        return False, "not a usable image (placeholder/too small/bad format)", b""
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            width, height = img.size
    except Exception:  # noqa: BLE001
        return False, "image did not decode", b""
    if width < 60 or height < 60:
        return False, f"too small ({width}x{height})", b""
    ratio = width / height if height else 0
    if not (0.4 <= ratio <= 1.1):
        return False, f"not cover-shaped ({width}x{height})", b""
    return True, f"{width}x{height} {ctype}", data


async def upload(client: httpx.AsyncClient, key: str, data: bytes, ctype: str) -> bool:
    base = settings.supabase_url.rstrip("/")
    headers = {
        "apikey": settings.supabase_service_role_key,
        "Authorization": f"Bearer {settings.supabase_service_role_key}",
        "Content-Type": ctype,
        "x-upsert": "false",  # never overwrite an existing object
    }
    res = await client.post(
        f"{base}/storage/v1/object/{BUCKET}/{key}", headers=headers, content=data
    )
    if res.status_code not in (200, 201):
        print(f"   upload {res.status_code}: {res.text[:200]}")
    return res.status_code in (200, 201)


def load_state() -> dict[str, Any]:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {}


def save_state(state: dict[str, Any]) -> None:
    STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")


def fetch_targets(client_db) -> list[dict]:
    """Imported books only, and only those still missing a cover."""
    targets: list[dict] = []
    for i in range(0, 5000, 500):
        rows = (
            client_db.table("books")
            .select("id,isbn,title,author,cover_image_url,metadata")
            .eq("metadata->>source", "stock-csv-import")
            .is_("cover_image_url", "null")
            .range(i, i + 499)
            .execute()
            .data
        )
        targets.extend(rows)
        if len(rows) < 500:
            break
    return targets


async def process_one(http, client_db, book: dict, apply: bool) -> dict[str, Any]:
    isbn = (book.get("isbn") or "").strip()
    record: dict[str, Any] = {"isbn": isbn, "title": book.get("title", "")}
    if not isbn:
        record["status"] = "no_isbn"
        return record

    await asyncio.sleep(1.2)  # Open Library: one request at a time, gently
    res = await http.get(OL_EDITION.format(isbn=isbn), follow_redirects=True)
    if res.status_code != 200:
        record["status"] = "not_found"
        record["detail"] = f"edition HTTP {res.status_code}"
        return record

    edition = res.json() or {}
    covers = [c for c in (edition.get("covers") or []) if isinstance(c, int) and c > 0]
    if not covers:
        record["status"] = "not_found"
        record["detail"] = "edition lists no cover"
        return record

    meta = book.get("metadata") or {}
    code = (meta.get("code") or "").strip() or "book"

    for cid in covers[:3]:
        ok, detail, data = await check_image(http, OL_COVER.format(cid=cid))
        if not ok:
            record["detail"] = detail
            continue
        key = f"{code}_{isbn}"  # storage_object_url() appends ".jpg" itself
        if not apply:
            record["status"] = "would_save"
            record["detail"] = f"{detail}; key={key}"
            return record
        uploaded = await upload(http, key + ".jpg", data, "image/jpeg")
        url = storage_object_url(key, "image/jpeg")
        if not uploaded:
            # "KeyAlreadyExists" from an earlier attempt is fine: the object is
            # there, so fall through to the read-back check below.
            existing = await http.get(url, follow_redirects=True)
            if existing.status_code != 200:
                record["status"] = "upload_failed"
                record["detail"] = detail
                return record
        readback = await http.get(url, follow_redirects=True)
        if readback.status_code != 200 or len(readback.content) < 1500:
            record["status"] = "upload_unreadable"
            return record
        client_db.table("books").update(
            {
                "cover_image_url": url,
                "cover_source": "openlibrary-isbn",
                "cover_checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
        ).eq("id", book["id"]).execute()
        record["status"] = "saved"
        record["detail"] = f"{detail}; {url}"
        return record

    record["status"] = "bad_image"
    return record


async def run(args: argparse.Namespace) -> None:
    from supabase import create_client

    client_db = create_client(settings.supabase_url, settings.supabase_service_role_key)
    targets = fetch_targets(client_db)
    print(f"imported books without a cover: {len(targets)}")

    state = load_state()
    pending = [b for b in targets if b["id"] not in state]
    print(f"already attempted: {len(state)}   to try now: {len(pending)}")
    if args.limit:
        pending = pending[: args.limit]
        print(f"limited to {len(pending)}")

    stats: dict[str, int] = {}
    headers = {"User-Agent": UA}
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(30.0, connect=10.0), headers=headers
    ) as http:
        for index, book in enumerate(pending, 1):
            try:
                record = await process_one(http, client_db, book, args.apply)
            except Exception as exc:  # noqa: BLE001
                record = {"isbn": book.get("isbn"), "status": "error",
                          "detail": f"{type(exc).__name__}: {exc}"[:200]}
            state[book["id"]] = record
            stats[record["status"]] = stats.get(record["status"], 0) + 1
            if index % 50 == 0:
                save_state(state)
                print(f"  {index}/{len(pending)}  {stats}")

    save_state(state)
    print("\n--- phase 2 result ---")
    for key, value in sorted(stats.items()):
        print(f"{key:16s} {value}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write covers")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()


