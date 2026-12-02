"""Locate the official Amazon product page for an ISBN via Google Shopping.

This is a *finder*, never a cover source. When Amazon's own directory/search is
unavailable (WAF challenge, blocked listing) we ask Google Shopping for the ISBN
and keep only links that point at the very marketplace named in the stock
sheet's WEB LINK (`amazon.com`, `amazon.co.uk`, …). The ASIN found that way is
then opened **on Amazon** and the cover is taken from that Amazon product page,
so the cover still comes from the specified source platform.

The cover is never taken from Google's image CDN (`encrypted-tbn0.gstatic.com`
etc.), and a Google hit without an Amazon link is discarded.

Google serves a JavaScript interstitial to plain HTTP clients; when that happens
we report it and the caller falls back to manual review — we do not attempt to
solve or bypass it.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import quote_plus, urlsplit

from app.services.cover_import.http import FetchError, RateLimiter

logger = logging.getLogger(__name__)

GOOGLE_HOST = "www.google.com"
_ASIN_PATH_RE = re.compile(r"/(?:[^/]+/)?(?:dp|gp/product)/([A-Z0-9]{10})")
_GOOGLE_BLOCK_MARKERS = (
    "unusual traffic",
    "enablejs",
    "/httpservice/retry/enablejs",
    "captcha",
    "detected unusual traffic",
)


class GoogleUnavailable(RuntimeError):
    """Google served a JS interstitial or refused the query."""


@dataclass
class LocatedProduct:
    domain: str
    asin: str
    url: str


def _amazon_domain(host: str) -> Optional[str]:
    host = (host or "").lower()
    if host == "amazon.com" or host.endswith(".amazon.com"):
        return "amazon.com"
    if host.startswith("www."):
        host = host[4:]
    if re.fullmatch(r"amazon\.(co\.uk|com\.au|in|de|ca)", host):
        return host
    return None


def amazon_links_in(html: str, isbn: str) -> list[LocatedProduct]:
    """Every amazon.* /dp/ASIN link found in the HTML, de-duplicated."""
    found: list[LocatedProduct] = []
    seen: set[tuple[str, str]] = set()
    for match in re.finditer(r"https?://[^\s\"'<>]+", html or ""):
        url = match.group(0).replace("&amp;", "&")
        try:
            parts = urlsplit(url)
        except ValueError:
            continue
        domain = _amazon_domain(parts.hostname or "")
        if not domain:
            continue
        asin = _ASIN_PATH_RE.search(parts.path or "")
        if not asin:
            continue
        key = (domain, asin.group(1))
        if key in seen:
            continue
        seen.add(key)
        found.append(
            LocatedProduct(
                domain=domain,
                asin=asin.group(1),
                url=f"https://www.{domain}/dp/{asin.group(1)}",
            )
        )
    return found


def is_interstitial(html: str) -> bool:
    lowered = (html or "").lower()
    return any(marker in lowered for marker in _GOOGLE_BLOCK_MARKERS)


async def locate_on_google(
    limiter: RateLimiter, isbn: str, wanted_domain: str
) -> Optional[LocatedProduct]:
    """Return the Amazon product page for `isbn` on `wanted_domain`, or None."""
    url = f"https://{GOOGLE_HOST}/search?tbm=shop&q={quote_plus(isbn)}&hl=en&gl=us"
    try:
        response = await limiter.get(GOOGLE_HOST, url)
    except FetchError as exc:
        raise GoogleUnavailable(f"Google request failed: {exc}") from exc
    if not response.ok:
        raise GoogleUnavailable(f"Google returned HTTP {response.status}")
    if is_interstitial(response.text):
        raise GoogleUnavailable("Google served its JavaScript interstitial")

    best: Optional[LocatedProduct] = None
    for link in amazon_links_in(response.text, isbn):
        if link.domain != wanted_domain:
            continue
        # Prefer a result where the ISBN itself appears near the link.
        if isbn in response.text:
            return link
        best = best or link
    return best
