"""Processing report — the downloadable CSV the brief asks for after a job.

Columns: CODE, ISBN, TITLE, AUTHOR, WEB LINK, Retrieved Product Title,
Retrieved ISBN, Previous Cover URL, New Cover URL, Processing Status,
Verification Result, Error Message, Processing Timestamp — plus two helper
columns (`Line`, `Category`) that never replace the required ones.

The status column ends with the report group code so the file sorts/reads as
the nine groups in section 14 (updated / not found / multiple matches / edition
mismatch / no cover / download failed / upload failed / needs approval / db
failed). Rows keep their original CSV order.
"""

from __future__ import annotations

import csv
import io
from typing import Any

REPORT_COLUMNS = [
    "CODE",
    "ISBN",
    "TITLE",
    "AUTHOR",
    "WEB LINK",
    "Source",
    "Retrieved Product Title",
    "Retrieved ISBN",
    "Source Record ID",          # Google volume id / Open Library edition id / ASIN
    "Source Product URL",
    "Candidates Considered",     # volumes/editions the source returned for this ISBN
    "Strict Checks",             # per-field result of the six-field gate
    "Previous Cover URL",
    "New Cover URL",
    "Processing Status",
    "Verification Result",
    "Error Message",
    "Processing Timestamp",
    "CSV Line",
    "Report Group",
]

# Section 7 of the brief: a report that separates what each source produced.
GROUP_LABELS = {
    "amazon_match": "Amazon match",
    "google_books_match": "Google Books match",
    "other_match": "Other-source match (Open Library / manual)",
    "not_found": "Not found",
    "different_edition": "Different edition",
    "missing_source_url": "Missing source URL",
    "image_download_failed": "Image download failed",
    "needs_review": "Manual review required",
    "pending": "Not processed yet",
    "skipped": "Skipped",
    "failed": "Failed",
}

_SOURCE_LABEL = {
    "amazon-isbn": "Amazon",
    "amazon-search": "Amazon",
    "amazon-via-google": "Amazon",
    "google-books": "Google Books",
    "google-books-isbn": "Google Books",
    "open-library": "Open Library",
    "openlibrary-isbn": "Open Library",
    "manual": "Manual upload",
}


def source_label(item: dict[str, Any]) -> str:
    via = (item.get("match_via") or "").split(" ")[0]
    if via in _SOURCE_LABEL:
        return _SOURCE_LABEL[via]
    source = (item.get("cover_source") or "").strip()
    return _SOURCE_LABEL.get(source, source or "—")


def report_group(item: dict[str, Any]) -> tuple[str, str]:
    """(group key, label) for one item — source first, then outcome."""
    status = item.get("status") or "Pending"
    error = (item.get("error_message") or "").lower()
    reason = (item.get("review_reason") or "").lower()
    verification = (item.get("verification") or "").lower()
    via = (item.get("match_via") or "").split(" ")[0]
    web_link = (item.get("web_link") or "").strip()

    if status == "Database Updated":
        if via.startswith("google"):
            return "google_books_match", GROUP_LABELS["google_books_match"]
        if via.startswith("openlibrary") or via == "manual":
            return "other_match", GROUP_LABELS["other_match"]
        return "amazon_match", GROUP_LABELS["amazon_match"]
    if status == "Not Found":
        if not web_link:
            return "missing_source_url", GROUP_LABELS["missing_source_url"]
        return "not_found", GROUP_LABELS["not_found"]
    if status == "Needs Manual Review":
        if "different edition" in reason or "isbn_mismatch" in verification:
            return "different_edition", GROUP_LABELS["different_edition"]
        return "needs_review", GROUP_LABELS["needs_review"]
    if status == "Skipped":
        return "skipped", GROUP_LABELS["skipped"]
    if status == "Failed":
        if not web_link and "web link" in error:
            return "missing_source_url", GROUP_LABELS["missing_source_url"]
        if "download" in error:
            return "image_download_failed", GROUP_LABELS["image_download_failed"]
        if "different edition" in reason:
            return "different_edition", GROUP_LABELS["different_edition"]
        return "failed", GROUP_LABELS["failed"]
    return "pending", GROUP_LABELS["pending"]


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return ""
    return str(value)


def _checks(value: Any) -> str:
    """`{"isbn": "match", …}` → `isbn=match; title_exact=exact; …`."""
    if not isinstance(value, dict):
        return _cell(value)
    return "; ".join(f"{key}={val}" for key, val in value.items())


def _candidates(value: Any, limit: int = 4) -> str:
    """The volumes/editions the source returned, one per line: id · title · isbn."""
    if not value:
        return ""
    if not isinstance(value, list):
        return _cell(value)
    parts: list[str] = []
    for entry in value[:limit]:
        if not isinstance(entry, dict):
            continue
        record = entry.get("volume") or entry.get("edition") or entry.get("asin") or ""
        title = (entry.get("title") or entry.get("product_title") or "")[:60]
        isbn = entry.get("isbn") or entry.get("product_isbn") or ""
        similarity = entry.get("title_similarity")
        suffix = f" ({similarity:.0%})" if isinstance(similarity, (int, float)) else ""
        parts.append(" · ".join(part for part in (record, isbn, title) if part) + suffix)
    if len(value) > limit:
        parts.append(f"+{len(value) - limit} more")
    return " | ".join(parts)


def build_report_csv(items: list[dict[str, Any]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
    writer.writerow(REPORT_COLUMNS)
    for item in sorted(items, key=lambda i: i.get("line_number") or 0):
        group_key, group_label = report_group(item)
        writer.writerow(
            [
                _cell(item.get("code")),
                _cell(item.get("isbn")),
                _cell(item.get("title")),
                _cell(item.get("author")),
                _cell(item.get("web_link")),
                source_label(item),
                _cell(item.get("product_title")),
                _cell(item.get("product_isbn")),
                _cell(item.get("product_asin")),
                _cell(item.get("product_url")),
                _candidates(item.get("candidates")),
                _checks(item.get("strict_checks")),
                _cell(item.get("previous_cover_url")),
                _cell(item.get("new_cover_url")),
                _cell(item.get("status")),
                _cell(item.get("verification")),
                _cell(item.get("error_message") or item.get("review_reason")),
                _cell(item.get("processed_at") or item.get("updated_at")),
                _cell(item.get("line_number")),
                group_label,
            ]
        )
    # BOM so Excel opens the accents/£/₹ characters correctly.
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")


def summary_counts(items: list[dict[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for item in items:
        key, _ = report_group(item)
        out[key] = out.get(key, 0) + 1
    return out
