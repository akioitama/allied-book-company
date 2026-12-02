"""Text/HTML helpers shared by the marketplace readers and the API."""

from __future__ import annotations

import html
import re
import unicodedata
from typing import Optional

_SPACES = re.compile(r"\s+")
_DASHES = {"\u2010", "\u2011", "\u2012", "\u2013", "\u2014", "\u2212"}


def ascii_safe(value: Optional[str]) -> Optional[str]:
    """ASCII-only text for HTTP headers, CSV reports and console logs on Windows.

    Product titles carry typographic dashes and curly quotes; header encoding in
    uvicorn/httpcore is latin-1, which raises on those characters. Storage keeps
    the real text; only outbound headers pass through here.
    """
    if value is None:
        return None
    text = "".join("-" if ch in _DASHES else ch for ch in value)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return _SPACES.sub(" ", text).strip()


def snippet(value: Optional[str], limit: int) -> str:
    text = ascii_safe(value) or ""
    return text if len(text) <= limit else text[: limit - 1] + "…".replace("…", ".")


def clean_html_text(value: Optional[str]) -> str:
    """Entity-decode and collapse whitespace (`&amp;` -> `&`)."""
    if not value:
        return ""
    return _SPACES.sub(" ", html.unescape(value)).strip()


def digits(value: Optional[str]) -> str:
    return re.sub(r"[^0-9Xx]", "", value or "").upper()
