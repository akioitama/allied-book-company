"""Manual cover upload — the final fallback when no source can supply one.

The admin uploads the publisher's cover for a specific book. The image goes
through the *same* validation as every retrieved cover (format, minimum size,
cover-like shape, not a blank/placeholder), is stored in the existing
`book-covers` bucket under its own key (`{CODE}_{ISBN}_manual.jpg`, so it never
overwrites a source cover), is read back from storage, and only then replaces
`books.cover_image_url` for the row whose stock CODE matches.

The book's ISBN is checked against the inventory record: the upload is refused
when the CODE does not exist or when the ISBN passed in does not belong to that
record.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from app.services.cover_import import provenance, statuses
from app.services.cover_import.images import ImageRejected, validate_cover
from app.services.cover_import.matching import isbn_variants
from app.services.cover_import.store import ITEMS_TABLE, Store, StoreError, now_iso
from app.services.cover_import.text import snippet
from app.services.cover_import.validate import clean_code, clean_isbn
from app.services.cover_pipeline import CoverHit, ensure_bucket, storage_object_exists, upload_cover_object

logger = logging.getLogger(__name__)

MANUAL_TAG = provenance.cover_source_value(provenance.MANUAL)  # "manual"


class ManualCoverError(ValueError):
    """The upload was refused (bad book, bad ISBN, unusable image)."""


def _safe(value: Optional[str]) -> str:
    import re

    return re.sub(r"[^A-Za-z0-9\-]+", "-", (value or "").strip()).strip("-") or "unknown"


async def apply_manual_cover(
    store: Store,
    *,
    code: str,
    isbn: str,
    data: bytes,
    filename: str = "",
    note: Optional[str] = None,
    item_id: Optional[str] = None,
    actor: str = "admin",
) -> dict[str, Any]:
    stock_code = clean_code(code)
    wanted_isbn = clean_isbn(isbn)
    if not stock_code:
        raise ManualCoverError("A stock CODE is required")
    if not wanted_isbn:
        raise ManualCoverError("An ISBN is required for a manual cover")
    if not data:
        raise ManualCoverError("The uploaded file is empty")

    book, matched_by, note_find = await store.find_book(stock_code, wanted_isbn)
    if not book:
        raise ManualCoverError(note_find or f"No book with CODE {stock_code}")
    book_isbn = clean_isbn(book.get("isbn13")) or clean_isbn(book.get("isbn"))
    if book_isbn and not (isbn_variants(book_isbn) & isbn_variants(wanted_isbn)):
        raise ManualCoverError(
            f"ISBN {wanted_isbn} does not belong to CODE {stock_code} "
            f"(that record is {book_isbn}) — upload refused"
        )

    try:
        image = validate_cover(data, filename)
    except ImageRejected as exc:
        raise ManualCoverError(f"The image was rejected: {exc}") from exc

    key = f"{_safe(stock_code)}_{_safe(book_isbn or wanted_isbn)}_manual"
    client = store.http_client()
    await ensure_bucket(client)
    url = await upload_cover_object(
        client, key, CoverHit(image.data, image.content_type, MANUAL_TAG)
    )
    if not url:
        raise ManualCoverError("The image could not be stored (upload failed)")
    if not await storage_object_exists(client, url):
        raise ManualCoverError("The stored image could not be read back — nothing was changed")

    updated = await store.update_cover_if_unchanged(
        book["id"],
        url=url,
        source=MANUAL_TAG,
        expected_cover_url=book.get("cover_image_url"),
    )
    if not updated:
        raise ManualCoverError(
            "The book's cover changed while you were working — reload the record and try again"
        )

    await _record_on_item(store, item_id, url, note, actor, image)
    logger.info("manual cover applied: %s (%s) by %s", stock_code, url.split("/")[-1], actor)
    return {
        "book_id": book["id"],
        "code": stock_code,
        "isbn": book_isbn or wanted_isbn,
        "matched_by": matched_by,
        "cover_image_url": url,
        "cover_source": MANUAL_TAG,
        "width": image.width,
        "height": image.height,
        "bytes": image.bytes,
        "previous_cover_url": book.get("cover_image_url"),
    }


async def _record_on_item(
    store: Store,
    item_id: Optional[str],
    url: str,
    note: Optional[str],
    actor: str,
    image,
) -> None:
    """Mark the job row as resolved by a manual upload (best effort)."""
    if not item_id:
        return
    try:
        item = await store.select_one(ITEMS_TABLE, {"id": f"eq.{item_id}", "select": "history"})
        if not item:
            return
        history = list(item.get("history") or [])
        history.append(
            {
                "at": now_iso(),
                "status": statuses.DB_UPDATED,
                "detail": snippet(
                    f"Manual cover uploaded by {actor}"
                    + (f" — {note}" if note else "")
                    + f" ({image.width}x{image.height})",
                    400,
                ),
            }
        )
        await store.patch(
            ITEMS_TABLE,
            {"id": f"eq.{item_id}"},
            {
                "status": statuses.DB_UPDATED,
                "stage_detail": "Manual cover uploaded",
                "match_via": MANUAL_TAG,
                "new_cover_url": url,
                "verification": "manual (admin supplied)",
                "processed_at": now_iso(),
                "updated_at": now_iso(),
                "history": history[-80:],
            },
        )
    except StoreError as exc:  # the cover is already live; never fail the request
        logger.warning("could not record the manual upload on item %s: %s", item_id, exc)
