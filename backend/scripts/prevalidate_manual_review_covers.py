"""Pre-validate all 43 manual-review covers WITHOUT writing anything.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.prevalidate_manual_review_covers

For each of the 43 rows this mirrors the production apply pipeline exactly:

  1. fetches the exact WEB LINK (one paced attempt, no CAPTCHA/auth bypass);
  2. if the link is a page, extracts candidate artwork from it;
  3. when the host labels the artwork with an unsupported wrapper (AVIF, or a
     real image served as octet-stream), retries that *same* URL in a format
     Pillow can decode;
  4. validates with the project's own `validate_cover`.

Nothing is uploaded and no database column is written. The result is written to
`docs/.excel-web-link-manual-prevalidation.json`.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from PIL import Image

from app.services.cover_import.images import ImageRejected, validate_cover
from app.services.cover_import.store import Store
from scripts.validate_excel_web_link_covers import (
    HEADERS,
    Pacer,
    blocked_reason,
    candidate_urls,
    cover_sized,
    fetch,
    image_shape_ok,
    object_key_for,
    parse_page,
    verify_book,
)

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
PLAN = DOCS / ".excel-web-link-plan.json"
PROTECTION = DOCS / ".excel-web-link-protection.json"
OUT = DOCS / ".excel-web-link-manual-prevalidation.json"

# ABE serves AVIF behind a `.jpg` name (`_SL300_FMavif_.jpg`); asking the same URL
# without the `_FMavif_` marker returns the same artwork as JPEG/WebP.
# Never a different source - the same file, in a format Pillow can decode.
AVIF_MARKER = re.compile(r"_FMavif_\.(?=[A-Za-z0-9]+$)", re.I)
SUPPORTED = {"image/jpeg", "image/png", "image/webp"}


def magic_format(data: bytes) -> Optional[str]:
    """Identify the real container from its bytes (hosts often mislabel)."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis"):
        return "image/avif"
    return None


def format_variants(url: str, served_type: str, detected: Optional[str]) -> list[str]:
    """The same supplied URL in a format Pillow can decode."""
    variants: list[str] = []
    if AVIF_MARKER.search(url):
        # The same supplied file, without ABE's AVIF marker (`.jpg` / `.webp`).
        variants.append(AVIF_MARKER.sub(".", url))
        variants.append(AVIF_MARKER.sub(".webp", url))
    if detected == "image/avif" or served_type == "image/avif":
        if url.lower().endswith(".webp"):
            variants.append(url[: -len(".webp")] + ".jpg")
    seen: set[str] = set()
    unique: list[str] = []
    for v in variants:
        if v != url and v not in seen:
            seen.add(v)
            unique.append(v)
    return unique


async def try_validate(
    client: httpx.AsyncClient, pacer: Pacer, url: str, referer: str
) -> tuple[Optional[Any], Optional[Any], str, str]:
    """Download `url` and validate it, trying a decodable format if needed.

    Returns (validated, fetched, used_url, note).
    """
    got = await fetch(client, pacer, url, referer)
    detected = magic_format(got.body)
    # `ok` requires HTTP 200 *and* a body; the type may still be a mislabel.
    if not got.ok and not (got.status == 200 and detected):
        return None, got, url, f"HTTP {got.status}"
    if detected in SUPPORTED:
        try:
            return validate_cover(got.body, url), got, url, ""
        except ImageRejected as exc:
            return None, got, url, str(exc)
    for variant in format_variants(url, got.content_type, detected):
        again = await fetch(client, pacer, variant, referer)
        if not (again.ok or (again.status == 200 and magic_format(again.body))):
            continue
        if magic_format(again.body) not in SUPPORTED:
            continue
        try:
            return validate_cover(again.body, variant), again, variant, ""
        except ImageRejected:
            continue
    return None, got, url, f"unsupported image format ({detected or got.content_type})"


async def evaluate(
    client: httpx.AsyncClient, pacer: Pacer, row: dict[str, Any]
) -> dict[str, Any]:
    """Decide one row: fetch the supplied link, extract, validate. Never writes."""
    record: dict[str, Any] = {
        "row": row["row"],
        "code": row["code"],
        "isbn": row["isbn"],
        "title": row["title"],
        "author": row.get("author"),
        "publisher": row.get("publisher"),
        "link": row["link"],
        "link_kind": row.get("link_kind"),
        "link_host": row.get("link_host"),
        "book_id": row.get("book_id"),
        "previous_cover_url": row.get("previous_cover_url"),
        "previous_cover_source": row.get("previous_cover_source"),
        "object_key": object_key_for(row),
        "status": "",
        "reason": "",
    }

    first = await fetch(client, pacer, row["link"])
    record["page_http"] = first.status
    record["page_content_type"] = first.content_type

    detected = magic_format(first.body)
    # Treat a genuinely decodable image as artwork even when the host labels it
    # `application/octet-stream` (CloudFront `.webp` does exactly that).
    first_is_image = first.is_image or (
        bool(first.body) and detected in SUPPORTED
    )
    if first_is_image and not first.is_image:
        record["note"] = f"served as {first.content_type or 'no type'} but the bytes are {detected}"

    if not first.ok and not first_is_image:
        record["status"] = "link_unavailable"
        record["reason"] = blocked_reason(first) or f"HTTP {first.status}"
        return record

    if first_is_image:
        record["page_url"] = first.final
        validated, fetched, used, note = await try_validate(client, pacer, first.final, row["link"])
        record["image_url"] = used
        if validated is None:
            record["status"] = "image_invalid"
            record["reason"] = note
            return record
        shape_ok, shape_note = image_shape_ok(validated)
        if not shape_ok or not cover_sized(validated):
            record["status"] = "image_invalid"
            record["reason"] = (
                shape_note if not shape_ok
                else f"{validated.width}x{validated.height}px is below the 150x200px minimum"
            )
            return record
        record.update(
            image_content_type=validated.content_type,
            image_width=validated.width,
            image_height=validated.height,
            image_aspect=validated.aspect,
            image_bytes=validated.bytes,
            image_sha1=hashlib.sha1(fetched.body).hexdigest(),
            validation=f"ok: {shape_note}",
            status="valid",
            reason="bare image URL supplied by the client; image integrity validated",
        )
        return record

    challenge = blocked_reason(first)
    if challenge:
        record["status"] = "link_unavailable"
        record["reason"] = challenge
        return record

    page = parse_page(first.text, first.final)
    record["page_url"] = first.final
    verdict = verify_book(row, page, "")
    record["match"] = verdict["fields"]
    record["page_evidence"] = verdict["evidence"]
    options = candidate_urls(page, first.final)
    record["candidates"] = [u for _, u in options]
    if not options:
        record["status"] = "no_artwork"
        record["reason"] = "the page offers no identifiable cover image"
        return record

    for group, url in options[:6]:
        validated, fetched, used, note = await try_validate(client, pacer, url, first.final)
        if validated is None or not cover_sized(validated):
            continue
        if not image_shape_ok(validated)[0]:
            continue
        record.update(
            image_url=used,
            image_group=group,
            image_content_type=validated.content_type,
            image_width=validated.width,
            image_height=validated.height,
            image_aspect=validated.aspect,
            image_bytes=validated.bytes,
            image_sha1=hashlib.sha1(fetched.body).hexdigest(),
            validation="ok: " + image_shape_ok(validated)[1],
            status="valid",
            reason=f"artwork extracted from the supplied page via {group}",
        )
        return record

    record["status"] = "image_invalid"
    record["reason"] = "no candidate artwork on the page passed validation"
    return record


async def main() -> int:
    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    protection = json.loads(PROTECTION.read_text(encoding="utf-8"))
    protected = set(protection.get("protected_book_ids") or [])
    rows = [r for r in plan["rows"] if r["status"] == "manual_review"]

    api_headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}
    pacer = Pacer(2.0)
    results: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0), headers=HEADERS) as client:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(60.0, connect=10.0), headers=api_headers
        ) as api:
            store = Store(api)
            for row in rows:
                if row["book_id"] in protected:
                    results.append(
                        {"row": row["row"], "code": row["code"], "status": "protected",
                         "reason": "Amazon automation cover"}
                    )
                    print(f"  {row['code']:7s} protected")
                    continue
                try:
                    rec = await evaluate(client, pacer, row)
                except Exception as exc:  # noqa: BLE001 - one row must not stop the run
                    rec = {"row": row["row"], "code": row["code"], "status": "error",
                           "reason": f"{type(exc).__name__}: {exc}"}
                live = await store.get_live_cover(row["book_id"]) or {}
                rec["live_cover_matches_plan"] = (
                    (live.get("cover_image_url") or "") == (row.get("previous_cover_url") or "")
                )
                results.append(rec)
                print(
                    f"  {row['code']:7s} {rec['status']:16s} "
                    f"{str(rec.get('image_width') or ''):>5}x{str(rec.get('image_height') or ''):<5} "
                    f"{str(rec.get('reason'))[:56]}",
                    flush=True,
                )

    counts: dict[str, int] = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    payload = {"checked": len(results), "status_counts": counts, "rows": results}
    OUT.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\nchecked {len(results)}  {counts}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
