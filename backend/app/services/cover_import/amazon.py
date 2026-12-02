"""Read Amazon search results and product pages for one ISBN.

Only public pages are read, with a normal desktop browser user agent, one
request at a time (the rate limiter lives in `http.py`). Nothing here tries to
get around Amazon's protection: a WAF challenge (`x-amzn-waf-action`, HTTP 202),
a CAPTCHA page or a 429 raises `SourceBlocked`, which the job records as
"Needs Manual Review" and stops hitting that marketplace for a cool-down.

Selectors (checked against live pages on 2026-11-27):

Search results     div[data-component-type="s-search-result"][data-asin]
                   .s-image (srcset carries higher-resolution variants)
                   h2 span (title), "by <author>" row
Product page       #rpi-attribute-book_details-isbn13 / -publisher /
                   -publication_date / -edition / -isbn10
                   #landingImage (data-a-old-hires, or the largest
                   data-a-dynamic-image entry — both are full-size sources)
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import quote_plus

from app.services.cover_import.http import FetchError, RateLimiter, Sentiment, client_for
from app.services.cover_import.text import clean_html_text, digits

logger = logging.getLogger(__name__)

_BLOCK_MARKERS = (
    "validatecaptcha",
    "api-services-support@amazon.com",
    "sorry, we just need to make sure",
    "enter the characters you see below",
    "type the characters you see in this image",
    "automated access to our website",
)
# Akamai bot-manager interstitial: a 200 page that only asks the browser to
# solve a proof-of-work and reload. Amazon sends it when it starts throttling.
_SOFT_CHALLENGE_MARKERS = (
    "triggerinterstitialchallenge",
    "/_sec/verify?provider=interstitial",
    "bm-verify=",
)
_ASIN_RE = re.compile(r"^[A-Z0-9]{10}$")
_IMAGE_HOST = "m.media-amazon.com/images/I/"
_IMAGE_VARIANT_RE = re.compile(r"\._[A-Za-z0-9,_+\-]+_\.(jpg|jpeg|png|webp)$", re.I)


@dataclass
class Listing:
    asin: str
    title: str = ""
    author: str = ""
    image_url: str = ""
    product_url: str = ""
    position: int = 0


@dataclass
class ProductPage:
    asin: str
    url: str
    title: str = ""
    author: str = ""
    publisher: str = ""
    publication_date: str = ""
    edition: str = ""
    isbn13: str = ""
    isbn10: str = ""
    binding: str = ""
    image_candidates: list[str] = field(default_factory=list)


class SourceBlocked(RuntimeError):
    """The marketplace refused automated access."""

    def __init__(self, domain: str, reason: str) -> None:
        super().__init__(f"{domain}: {reason}")
        self.domain = domain
        self.reason = reason


def is_block_page(html: str) -> bool:
    lowered = (html or "").lower()
    return any(marker in lowered for marker in _BLOCK_MARKERS)


def is_soft_challenge(html: str) -> bool:
    """True for the Akamai "verify and reload" interstitial (HTTP 200, no data).

    Following it would mean solving a proof-of-work the page injects, which the
    tool deliberately does not do. The job treats it exactly like a hard block:
    the row is flagged for manual review and that marketplace rests for the
    configured cool-down.
    """
    lowered = (html or "").lower()
    if any(marker in lowered for marker in _SOFT_CHALLENGE_MARKERS):
        return True
    # A tiny page with no listing markup is not a search result either.
    return len(lowered) < 4000 and "data-asin" not in lowered and "producttitle" not in lowered


def strip_image_variant(url: str) -> str:
    """`…/I/51jB0hqTSWL._AC_UY218_.jpg` -> `…/I/51jB0hqTSWL.jpg` (full size)."""
    if not url or _IMAGE_HOST not in url:
        return url
    return _IMAGE_VARIANT_RE.sub(r".\1", url)


def candidate_score(url: str) -> int:
    """Higher = more likely the full-size cover. Amazon's zoom endpoint
    (THUMBZILLA) serves the largest scan; `_TT`/`_QL65` are listing thumbnails."""
    score = 0
    if "THUMBZILLA" in url:
        score += 3
    if _IMAGE_VARIANT_RE.search(url):
        score -= 1
    if re.search(r"\._[A-Z]{2}\d+_", url):
        score -= 1
    return score


def _attribute_value(html: str, key: str) -> str:
    marker = f'id="rpi-attribute-book_details-{key}"'
    idx = html.find(marker)
    if idx < 0:
        return ""
    end = html.find("</li>", idx)
    block = html[idx : end if end > 0 else idx + 3000]
    m = re.search(r'rpi-attribute-value">.*?<span>\s*(.*?)\s*</span>', block, re.S)
    return clean_html_text(m.group(1)) if m else ""


def parse_product_page(html: str, asin: str, url: str) -> ProductPage:
    page = ProductPage(asin=asin, url=url)

    m = re.search(r'<span id="productTitle"[^>]*>(.*?)</span>', html, re.S)
    page.title = clean_html_text(m.group(1)) if m else ""
    m = re.search(r'class="author[^"]*"[^>]*>\s*<a[^>]*>(.*?)</a>', html, re.S) or re.search(
        r'id="bylineInfo"[^>]*>(.*?)</a>', html, re.S
    )
    page.author = clean_html_text(m.group(1)) if m else ""

    page.publisher = _attribute_value(html, "publisher")
    page.publication_date = _attribute_value(html, "publication_date")
    page.edition = _attribute_value(html, "edition")
    page.isbn13 = digits(_attribute_value(html, "isbn13"))
    page.isbn10 = digits(_attribute_value(html, "isbn10"))
    page.binding = _attribute_value(html, "binding")

    # Older layout: detail bullets ("Publisher: Pearson; 2nd edition (2018)").
    for label, attr in (
        ("Publisher", "publisher"),
        ("Publication date", "publication_date"),
        ("ISBN-13", "isbn13"),
        ("ISBN-10", "isbn10"),
        ("Binding", "binding"),
    ):
        if getattr(page, attr):
            continue
        m = re.search(
            rf"{re.escape(label)}\s*</span>\s*<span[^>]*>\s*:?\s*([^<]{{2,120}})</span>", html
        )
        if m:
            value = clean_html_text(m.group(1))
            setattr(page, attr, digits(value) if attr.startswith("isbn") else value)

    candidates: list[str] = []
    m = re.search(r'id="landingImage"[^>]*data-a-old-hires="([^"]+)"', html)
    if m:
        candidates.append(clean_html_text(m.group(1)))
    m = re.search(r'id="landingImage"[^>]*data-a-dynamic-image="([^"]+)"', html)
    if m:
        try:
            for raw in json.loads(m.group(1).replace("&quot;", '"')):
                candidates.append(raw)
        except (ValueError, TypeError):
            pass
    for pattern in (
        r'"hiRes"\s*:\s*"([^"]+\.(?:jpg|jpeg|png|webp))"',
        r'"large"\s*:\s*"([^"]+\.(?:jpg|jpeg|png|webp))"',
        r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"',
    ):
        m = re.search(pattern, html)
        if m:
            candidates.append(clean_html_text(m.group(1)))

    seen: set[str] = set()
    ordered: list[tuple[int, str]] = []
    for raw in candidates:
        if not raw or _IMAGE_HOST not in raw:
            continue
        image_url = raw if raw.startswith("http") else "https:" + raw.lstrip(":")
        if image_url in seen:
            continue
        seen.add(image_url)
        ordered.append((candidate_score(image_url), image_url))
    ordered.sort(key=lambda item: item[0], reverse=True)
    page.image_candidates = [strip_image_variant(u) for _, u in ordered]
    return page


def parse_search_results(html: str, domain: str) -> list[Listing]:
    listings: list[Listing] = []
    amp = chr(38) + "amp;"
    text = (html or "").replace(amp, "&")
    # A result block is the opening tag carrying the product ASIN:
    #   <div role="listitem" data-asin="0B0..." ... data-component-type="s-search-result">
    # Matching on the ASIN container keeps working when Amazon reorders the
    # attributes (it currently emits data-asin early and data-component-type late).
    starts = list(re.finditer(r'<div[^>]*data-asin="[A-Z0-9]{10}"[^>]*>', text))
    for position, match in enumerate(starts[:24], start=1):
        asin = re.search(r'data-asin="([A-Z0-9]{10})"', match.group(0))
        if not asin:
            continue
        end = starts[position].start() if position < len(starts) else len(text)
        block = text[match.end() : end]
        listing = Listing(asin=asin.group(1), position=position)

        href = re.search(r'href="(/[^"]*?/(?:dp|gp/product)/[A-Z0-9]{10})', block)
        listing.product_url = (
            f"https://www.{domain}{clean_html_text(href.group(1))}"
            if href
            else f"https://www.{domain}/dp/{listing.asin}"
        )

        title = re.search(r"<h2[^>]*>(.*?)</h2>", block, re.S)
        if title:
            listing.title = clean_html_text(re.sub(r"<[^>]+>", " ", title.group(1)))

        author = re.search(
            r'<span class="a-size-base">\s*by\s*</span>\s*<span[^>]*>(.*?)</span>', block, re.S
        ) or re.search(r"a-color-secondary[^>]*>\s*by\s+(.*?)</span>", block, re.S)
        listing.author = clean_html_text(author.group(1)) if author else ""

        img = re.search(r'<img[^>]+class="s-image"[^>]*>', block)
        if img:
            tag = img.group(0)
            srcset = re.search(r'srcset="([^"]+)"', tag)
            src = re.search(r'src="([^"]+)"', tag)
            best = ""
            if srcset:
                entries = [
                    part.strip().split(" ")[0]
                    for part in clean_html_text(srcset.group(1)).split(",")
                    if part.strip()
                ]
                best = entries[-1] if entries else ""
            if not best and src:
                best = src.group(1)
            listing.image_url = strip_image_variant(best) if best else ""

        listings.append(listing)
    return listings


@dataclass
class AmazonReader:
    """Search + product page for one marketplace (e.g. `amazon.com`)."""

    domain: str
    limiter: RateLimiter

    def _check(self, response) -> None:
        if response.sentiment is Sentiment.BLOCKED:
            raise SourceBlocked(self.domain, "marketplace answered with a bot challenge")
        if response.sentiment is Sentiment.RATE_LIMITED:
            raise SourceBlocked(self.domain, "marketplace returned HTTP 429 (rate limited)")

    async def search(self, isbn: str) -> list[Listing]:
        url = f"https://www.{self.domain}/s?k={quote_plus(isbn)}&i=stripbooks"
        try:
            response = await self.limiter.get(
                self.domain, url, referer=f"https://www.{self.domain}/"
            )
        except FetchError as exc:
            raise SourceBlocked(self.domain, f"search request failed: {exc}") from exc
        self._check(response)
        if response.status != 200:
            raise SourceBlocked(self.domain, f"search returned HTTP {response.status} for the ISBN")
        if is_soft_challenge(response.text):
            self.limiter.mark_blocked(self.domain, "bot-verification interstitial")
            raise SourceBlocked(
                self.domain, "marketplace sent its bot-verification page instead of results"
            )
        if is_block_page(response.text):
            raise SourceBlocked(self.domain, "search returned a CAPTCHA page")
        return parse_search_results(response.text, self.domain)

    async def product(self, asin: str) -> ProductPage:
        if not _ASIN_RE.match(asin or ""):
            raise ValueError(f"invalid ASIN {asin!r}")
        url = f"https://www.{self.domain}/dp/{asin}"
        try:
            response = await self.limiter.get(
                self.domain, url, referer=f"https://www.{self.domain}/"
            )
        except FetchError as exc:
            raise SourceBlocked(self.domain, f"product request failed: {exc}") from exc
        self._check(response)
        if response.status != 200:
            raise SourceBlocked(self.domain, f"product page returned HTTP {response.status}")
        if is_soft_challenge(response.text):
            self.limiter.mark_blocked(self.domain, "bot-verification interstitial")
            raise SourceBlocked(
                self.domain, "marketplace sent its bot-verification page for the product"
            )
        if is_block_page(response.text):
            raise SourceBlocked(self.domain, "product page returned a CAPTCHA page")
        return parse_product_page(response.text, asin, url)


def reader_for(domain: str, limiter: Optional[RateLimiter] = None) -> AmazonReader:
    return AmazonReader(domain=domain, limiter=limiter or client_for())
