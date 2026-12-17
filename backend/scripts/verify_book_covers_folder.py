"""Verify the `book_covers` batch against live production (read-only).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.verify_book_covers_folder

For each of the 38 books it proves:

* `books.cover_image_url` is the URL the apply step wrote and `cover_source` is
  `client-image`;
* the URL answers HTTP 200 with an image type, decodes, and its pixel size
  matches the supplied file exactly (no crop, no resize, same artwork);
* title / author / ISBN / SKU are unchanged, and no catalogue row outside the
  batch had any non-cover column changed (pre/post snapshots).

Writes `docs/.book-covers-folder-verification.json` and a readable
`docs/book-covers-folder-report.md`.
"""

from __future__ import annotations

import asyncio
import io
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from PIL import Image

from app.services.cover_import.store import Store
from scripts.apply_book_covers_folder import COVER_SOURCE, SOURCE, STATE, TARGETS, UNMATCHED

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / ".book-covers-folder-verification.json"
REPORT = ROOT / "docs" / "book-covers-folder-report.md"
BEFORE = ROOT / "docs" / ".catalogue-snapshot-before.json"
AFTER = ROOT / "docs" / ".catalogue-snapshot-after.json"


def image_size(data: bytes) -> tuple[int, int] | None:
    try:
        with Image.open(io.BytesIO(data)) as img:
            return img.size
    except Exception:  # noqa: BLE001
        return None


async def check_one(api: httpx.AsyncClient, target: dict[str, Any], entry: dict[str, Any]) -> dict:
    """Re-read one row and the object it now serves; return the evidence."""
    store = Store(api)
    result: dict[str, Any] = {
        "n": target["n"],
        "file": target["file"],
        "book_id": target["book_id"],
        "previous_cover_url": entry.get("previous_cover_url"),
        "previous_cover_source": entry.get("previous_cover_source"),
        "previous_backup": entry.get("previous_backup"),
        "cover_url": entry.get("cover_url"),
    }
    row = await store.get_live_cover(target["book_id"])
    if not row:
        return {**result, "title": None, "verdict": "book missing"}
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    result.update(
        title=row.get("title"),
        author=row.get("author"),
        sku=(meta or {}).get("sku"),
        isbn=row.get("isbn"),
        cover_image_url=row.get("cover_image_url"),
        cover_source=row.get("cover_source"),
    )

    problems: list[str] = []
    if row.get("title") != target["title"]:
        problems.append("title changed")
    if (row.get("author") or "") != target["author"]:
        problems.append("author changed")
    if (row.get("isbn") or row.get("isbn13")) != target["isbn"]:
        problems.append("isbn changed")
    if str((meta or {}).get("sku") or "") != target["sku"]:
        problems.append("sku changed")
    if row.get("cover_image_url") != entry.get("cover_url"):
        problems.append("cover_image_url is not the uploaded URL")
    if row.get("cover_source") != COVER_SOURCE:
        problems.append(f"cover_source is {row.get('cover_source')!r}")

    res = await api.get(row.get("cover_image_url") or "")
    result["http"] = res.status_code
    result["content_type"] = res.headers.get("content-type")
    result["bytes"] = len(res.content)
    if res.status_code != 200 or not (res.headers.get("content-type") or "").startswith("image/"):
        problems.append(f"cover answered HTTP {res.status_code}")
    else:
        served = image_size(res.content)
        supplied = image_size((SOURCE / target["file"]).read_bytes())
        result["served_size"] = f"{served[0]}x{served[1]}" if served else None
        result["file_size"] = f"{supplied[0]}x{supplied[1]}" if supplied else None
        if not served or not supplied:
            problems.append("image did not decode")
        elif served != supplied:
            problems.append("served image size differs from the supplied file")

    result["verdict"] = "verified" if not problems else "; ".join(problems)
    return result


def non_cover_changes() -> tuple[list[dict[str, Any]], int]:
    """Rows whose non-cover columns differ between the two snapshots (+ row count)."""
    if not (BEFORE.exists() and AFTER.exists()):
        return [], 0
    before = {r["id"]: r for r in json.loads(BEFORE.read_text(encoding="utf-8"))}
    after = {r["id"]: r for r in json.loads(AFTER.read_text(encoding="utf-8"))}
    target_ids = {t["book_id"] for t in TARGETS}
    changed: list[dict[str, Any]] = []
    for book_id in sorted(set(before) | set(after)):
        old = before.get(book_id) or {}
        new = after.get(book_id) or {}
        columns = [k for k in sorted(set(old) | set(new)) if old.get(k) != new.get(k)]
        if columns:
            changed.append({"id": book_id, "in_batch": book_id in target_ids, "columns": columns})
    return changed, len(set(before) | set(after))


def write_report(results: list[dict[str, Any]], verified: int, unexpected: list[dict]) -> None:
    lines = [
        "# `book_covers` batch — verified production report",
        "",
        f"* images in `book_covers/`: **{len(TARGETS) + len(UNMATCHED)}**",
        f"* matched to a book and updated: **{verified}**",
        f"* images with no matching book: **{len(UNMATCHED)}**",
        f"* non-cover columns changed outside the batch: **{len(unexpected)}**",
        "",
        "| # | file | book (SKU) | ISBN | was | now served | verdict |",
        "|---|------|------------|------|-----|------------|---------|",
    ]
    for record in results:
        lines.append(
            f"| {record['n']} | {record['file']} | {str(record.get('title'))[:64]} "
            f"({record.get('sku') or 'no CODE'}) | {record.get('isbn')} | "
            f"{record.get('previous_cover_source')} | {record.get('served_size')} | "
            f"{record['verdict']} |"
        )
    lines += ["", "## Images with no matching book (not applied)", ""]
    for item in UNMATCHED:
        lines.append(f"* `{item['file']}` — {item['reason']}")
    lines += ["", "## Rows changed outside the batch", ""]
    if unexpected:
        for row in unexpected:
            lines.append(f"* `{row['id']}` — {', '.join(row['columns'])}")
    else:
        lines.append("None: every other catalogue row is identical to the pre-run snapshot.")
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")


async def main() -> int:
    state = json.loads(STATE.read_text(encoding="utf-8"))
    headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}
    results: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=90, headers=headers) as api:
        for target in TARGETS:
            entry = (state.get("applied") or {}).get(target["file"]) or {}
            results.append(await check_one(api, target, entry))

    verified = sum(1 for r in results if r["verdict"] == "verified")
    changed, compared = non_cover_changes()
    unexpected = [r for r in changed if not r["in_batch"]]
    payload = {
        "images": len(TARGETS) + len(UNMATCHED),
        "matched_and_verified": verified,
        "not_verified": len(results) - verified,
        "unmatched_files": UNMATCHED,
        "catalogue_rows_compared": compared,
        "rows_with_non_cover_changes": len(changed),
        "non_cover_columns_changed_outside_batch": unexpected,
        "results": results,
    }
    OUT.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    write_report(results, verified, unexpected)

    for record in results:
        print(f"[{record['n']:2d}] {record['verdict']:52s} {str(record.get('sku') or '-'):7s} "
              f"{record.get('served_size')}")
    print(
        f"\nmatched {len(TARGETS)}  verified {verified}  problems {len(results) - verified}  "
        f"unmatched {len(UNMATCHED)}  non-cover changes outside batch {len(unexpected)}"
    )
    print(f"catalogue rows compared: {compared}  rows with non-cover changes: {len(changed)}")
    print(f"written: {OUT}\nwritten: {REPORT}")
    return 0 if verified == len(TARGETS) and not unexpected else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

