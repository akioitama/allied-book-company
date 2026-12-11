"""Phases 3-5 - visit every supplied WEB LINK, extract, verify and validate.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.validate_excel_web_link_covers --limit 5
    .venv\\Scripts\\python.exe -m scripts.validate_excel_web_link_covers --resume

Read-only against production: images are downloaded into memory and never
uploaded here (`apply_excel_web_link_covers` does the writes).

Per row, in order:

  1. **Protection** - a book whose cover the Amazon automation applied (see
     `scripts.excel_web_link_protection`) is never processed.
  2. **Structure** - blank link, our own storefront page, no production record,
     invalid ISBN.
  3. **Visit** - the exact URL from the sheet, one request at a time with a
     `REQUEST_DELAY` pause between page requests. A 403/429/503/CAPTCHA answer is
     never retried and never bypassed: the row is recorded as inaccessible.
  4. **Extract** - JSON-LD `image`, then `og:image` / `twitter:image`, then the
     main product image element, then other cover-shaped artwork. Logos,
     banners, author photos, site chrome and placeholder tiles are refused.
  5. **Verify the book** - ISBN first (13/10 equivalence), then title, author,
     publisher, year and edition. A page naming a different ISBN is rejected.
     A page publishing no ISBN needs independent bibliographic agreement, and
     that is always flagged `manual_review` - it is never written automatically.
  6. **Validate the image** - the project's own `validate_cover`
     (`cover_import.images`), plus the aspect/shape sanity checks. A landscape
     image is *inspected*, not auto-rejected: it must sit in 0.45-1.05 like any
     other cover or it is recorded with the reason it was refused.

Decisions (`status`):

    ready             validated cover, book proven, safe to write
    same_cover        production already serves this exact image (sha1 equal)
    no_link           WEB LINK empty
    internal          WEB LINK is one of our own storefront pages
    not_in_prod       no production book for this ISBN/CODE
    bad_isbn          missing / invalid ISBN on the sheet line
    protected         cover applied by the Amazon automation - untouched
    link_unavailable  HTTP error, timeout, blocked or non-image response
    isbn_mismatch     the page or artwork names a different ISBN
    metadata_conflict the ISBN agrees but another field contradicts the book
    image_rejected    the artwork failed validation
    manual_review     nothing conclusively wrong, but not provable either
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import hashlib
import html
import ipaddress
import json
import re
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.images import CoverImage, ImageRejected, validate_cover
from app.services.cover_import.matching import InventoryBook, ProductListing, isbn_variants
from app.services.cover_import.publishers import classify_publisher
from app.services.cover_import.store import Store
from app.services.cover_import.title_match import norm_text, title_similarity
from app.services.cover_import.validate import clean_isbn, isbn_checksum_ok

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
MANIFEST = DOCS / ".excel-web-link-manifest.json"
PROTECTION = DOCS / ".excel-web-link-protection.json"
PLAN = DOCS / ".excel-web-link-plan.json"

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
HEADERS = {"User-Agent": UA, "Accept": "image/*,text/html;q=0.9,*/*;q=0.8"}
# One page request every four seconds (the task's pacing requirement).
REQUEST_DELAY = 4.0
# Refuse to fetch anything that is not a public http(s) host.
FORBIDDEN_HOSTS = {"localhost", "localhost.localdomain"}

# Evidence that proves the artwork belongs to this book.
ISBN_EXACT = "isbn-exact"        # the page (JSON-LD / spec) states this ISBN
ISBN_PAGE = "isbn-page"          # this ISBN is printed somewhere on the page
ISBN_FILENAME = "isbn-filename"  # the artwork filename states this ISBN
TITLE_EVIDENCE = "title-author"  # no ISBN published; title + author agree
VERIFIED = {ISBN_EXACT, ISBN_PAGE, ISBN_FILENAME}


# ---------------------------------------------------------------------------
# URL helpers
# ---------------------------------------------------------------------------

def safe_url(url: str) -> tuple[bool, str]:
    """True when the link is a public http(s) URL we may fetch."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False, "not a URL"
    if parts.scheme not in {"http", "https"}:
        return False, f"scheme {parts.scheme!r} is not http(s)"
    host = (parts.hostname or "").lower()
    if not host:
        return False, "no host"
    if host in FORBIDDEN_HOSTS or host.endswith(".local"):
        return False, "internal host"
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return True, ""
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
        return False, "internal address"
    return True, ""


def isbns_in(text: str) -> set[str]:
    """Every plausible ISBN-13/ISBN-10 written in a URL, filename or page."""
    found: set[str] = set()
    for run in re.findall(r"(?<!\d)(97[89]\d{10})(?!\d)", text or ""):
        if isbn_checksum_ok(run):
            found.add(run)
    for run in re.findall(r"(?<!\d)(\d{9}[\dXx])(?!\d)", text or ""):
        if isbn_checksum_ok(run.upper()):
            found.add(run.upper())
    return found


def names_our_isbn(text: str, isbn: str) -> tuple[bool, set[str]]:
    wanted = isbn_variants(isbn)
    named = isbns_in(text)
    return bool(wanted & named), named


# ---------------------------------------------------------------------------
# Fetching (one request at a time, paced)
# ---------------------------------------------------------------------------

class Fetched:
    """One HTTP result: status, content type, body and the final URL."""

    def __init__(self, url: str, status: int, content_type: str, body: bytes, final: str):
        self.url = url
        self.status = status
        self.content_type = content_type
        self.body = body
        self.final = final

    @property
    def ok(self) -> bool:
        return self.status == 200 and bool(self.body)

    @property
    def is_image(self) -> bool:
        return self.content_type.startswith("image/")

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "ignore")


class Pacer:
    """Keeps a minimum gap between two requests to the same host."""

    def __init__(self, delay: float) -> None:
        self.delay = delay
        self._last: dict[str, float] = {}

    async def wait(self, url: str) -> None:
        host = urlsplit(url).netloc.lower()
        last = self._last.get(host)
        if last is not None:
            remaining = self.delay - (time.monotonic() - last)
            if remaining > 0:
                await asyncio.sleep(remaining)
        self._last[host] = time.monotonic()


async def fetch(client: httpx.AsyncClient, pacer: Pacer, url: str, referer: str = "") -> Fetched:
    """GET one URL, paced. Every outcome is returned, never raised."""
    allowed, why = safe_url(url)
    if not allowed:
        return Fetched(url, 0, f"refused/{why}", b"", url)
    await pacer.wait(url)
    headers = dict(HEADERS)
    if referer:
        headers["Referer"] = referer
    try:
        res = await client.get(url, headers=headers, follow_redirects=True)
    except httpx.HTTPError as exc:
        return Fetched(url, 0, f"error/{exc.__class__.__name__}", b"", url)
    return Fetched(
        url,
        res.status_code,
        (res.headers.get("content-type") or "").split(";")[0].strip().lower(),
        res.content,
        str(res.url),
    )


def blocked_reason(result: Fetched) -> str:
    """Why a response cannot be used - an access control is never worked around."""
    if result.status in (401, 403):
        return f"HTTP {result.status} - the site refuses automated access (not bypassed)"
    if result.status == 429:
        return "HTTP 429 - the site is rate limiting this client (not retried)"
    if result.status == 503:
        return "HTTP 503 - the site is temporarily unavailable (not retried)"
    if result.status == 202:
        return "HTTP 202 - an anti-bot interstitial was served (not bypassed)"
    if result.status == 0:
        return f"request failed ({result.content_type})"
    if result.status != 200:
        return f"HTTP {result.status}"
    body = result.text[:6000].lower()
    if any(
        marker in body
        for marker in ("validatecaptcha", "triggerinterstitialchallenge", "cf-challenge",
                       "just a moment...", "robot check", "are you a robot")
    ):
        return "the site served a CAPTCHA / bot challenge (not bypassed)"
    return ""


# ---------------------------------------------------------------------------
# Page parsing: JSON-LD -> OpenGraph/Twitter -> main product image -> markup
# ---------------------------------------------------------------------------

LD_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.I | re.S
)
META_RE = re.compile(r"<meta\b[^>]*>", re.I)
TAG_RE = re.compile(r"<[^>]+>")

# Artwork we must never mistake for a cover: site chrome, logos, banners,
# author photographs and placeholder tiles.
CHROME_WORDS = (
    "logo", "icon", "sprite", "banner", "placeholder", "avatar", "author", "author-photo",
    "flag", "payment", "social", "loading", "no-image", "noimage", "coming-soon",
    "default", "watermark", "background", "advert", "promo",
)
CHROME_PATH = re.compile(
    r"/(logos?|icons?|ui|theme|layout|nav|footer|header|social|banners?|adverts?)/", re.I
)


def meta_map(page: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for tag in META_RE.findall(page):
        key = re.search(r'(?:property|name|itemprop)=["\']([^"\']+)["\']', tag, re.I)
        value = re.search(r'content=["\']([^"\']*)["\']', tag, re.I)
        if key and value:
            found.setdefault(key.group(1).strip().lower(), html.unescape(value.group(1).strip()))
    return found


def ld_objects(page: str) -> list[dict[str, Any]]:
    """Every JSON-LD node on the page, flattened (incl. @graph children)."""
    objects: list[dict[str, Any]] = []
    for raw in LD_RE.findall(page):
        try:
            data = json.loads(raw.strip())
        except ValueError:
            continue
        stack: list[Any] = data if isinstance(data, list) else [data]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                objects.append(node)
                for key in ("@graph", "mainEntity", "itemOffered", "hasVariant"):
                    child = node.get(key)
                    if isinstance(child, list):
                        stack.extend(child)
                    elif isinstance(child, dict):
                        stack.append(child)
            elif isinstance(node, list):
                stack.extend(node)
    return objects


def ld_image(node: dict[str, Any]) -> str:
    image = node.get("image")
    if isinstance(image, str):
        return image
    if isinstance(image, dict):
        return str(image.get("url") or image.get("contentUrl") or "")
    if isinstance(image, list):
        for entry in image:
            found = ld_image({"image": entry})
            if found:
                return found
    return ""


def text_of(value: str) -> str:
    return html.unescape(TAG_RE.sub(" ", value or "")).strip()


def parse_page(page: str, page_url: str = "") -> dict[str, Any]:
    """Everything the page states about the book, plus its candidate images.

    Images are grouped in the order they must be tried: `jsonld` -> `og` ->
    `main` (the product gallery) -> `other` (other cover-shaped artwork).
    """
    meta = meta_map(page)
    objects = ld_objects(page)

    isbns: set[str] = set()
    titles: list[str] = []
    authors: list[str] = []
    publishers: list[str] = []
    years: list[str] = []
    jsonld_images: list[str] = []
    for node in objects:
        for key in ("isbn", "gtin13", "gtin", "sku", "productID", "mpn"):
            value = node.get(key)
            for candidate in value if isinstance(value, list) else [value]:
                text = re.sub(r"[^0-9Xx]", "", str(candidate or ""))
                if len(text) in (10, 13):
                    isbns.add(text.upper())
        if node.get("name"):
            titles.append(text_of(str(node["name"])))
        raw_author = node.get("author")
        for author in raw_author if isinstance(raw_author, list) else [raw_author]:
            if isinstance(author, dict) and author.get("name"):
                authors.append(text_of(str(author["name"])))
            elif isinstance(author, str):
                authors.append(text_of(author))
        raw_pub = node.get("publisher")
        for publisher in raw_pub if isinstance(raw_pub, list) else [raw_pub]:
            if isinstance(publisher, dict) and publisher.get("name"):
                publishers.append(text_of(str(publisher["name"])))
            elif isinstance(publisher, str):
                publishers.append(text_of(publisher))
        for key in ("datePublished", "copyrightYear"):
            if node.get(key):
                years.append(str(node[key]))
        found_image = ld_image(node)
        if found_image:
            jsonld_images.append(found_image)

    og_images = [
        meta[key]
        for key in ("og:image:secure_url", "og:image", "twitter:image", "twitter:image:src")
        if meta.get(key)
    ]
    for key in ("og:title", "twitter:title"):
        if meta.get(key):
            titles.append(html.unescape(meta[key]))
    for key in ("book:author", "og:author"):
        if meta.get(key):
            authors.append(html.unescape(meta[key]))
    for key in ("book:release_date", "product:release_date"):
        if meta.get(key):
            years.append(meta[key])
    if meta.get("og:site_name"):
        publishers.append(html.unescape(meta["og:site_name"]))

    page_isbns = {
        text.upper()
        for raw in re.findall(r"(?:97[89][\d\s\-]{10,17}\d|(?<![\d])[\d][\d\s\-]{8,14}[\dXx])", page)
        for text in [re.sub(r"[^0-9Xx]", "", raw)]
        if len(text) in (10, 13) and isbn_checksum_ok(text.upper())
    }
    return {
        "meta": meta,
        "isbns": isbns,
        "page_isbns": page_isbns,
        "titles": [t for t in titles if t],
        "authors": [a for a in authors if a],
        "publishers": [p for p in publishers if p],
        "years": [y for y in years if y],
        "images": {
            "jsonld": jsonld_images,
            "og": og_images,
            "main": main_product_images(page),
            "other": other_cover_images(page, page_url),
        },
    }


IMG_RE = re.compile(r"<img\b[^>]*>", re.I)
# Product-gallery containers that carry the main image URL in a data attribute
# (Amazon's `landingImage` is an `<input>`, not an `<img>`).
MAIN_BLOCK_RE = re.compile(
    r"<(?:img|input|div|a|picture|source)\b[^>]*"
    r"(?:id|class|data-a-image-name)\s*=\s*[\"'][^\"']*"
    r"(?:landingImage|imgBlkFront|main-image|mainImage|product-image|productImage|"
    r"product-gallery|productGallery|product__media|gallery-image|zoom-image)[^\"']*[\"'][^>]*>",
    re.I,
)
DYNAMIC_IMAGE_ATTRS = ("data-a-dynamic-image", "data-a-image", "data-dynamic-image")
MAIN_CONTEXT = re.compile(
    r"(product[-_]?(gallery|image|photo|media|thumb)|gallery|main[-_]?image|"
    r"product-image|zoom|magnif|pdp|book[-_]?cover|cover[-_]?image)",
    re.I,
)
LAZY_ATTRS = (
    "data-zoom-image", "data-old-hires", "data-large_image", "data-large-file",
    "data-original", "data-src", "data-lazy-src", "src",
)


def _attr(tag: str, name: str) -> str:
    match = re.search(rf'{name}\s*=\s*["\']([^"\']+)["\']', tag, re.I)
    return html.unescape(match.group(1).strip()) if match else ""


def _img_source(tag: str) -> str:
    for name in LAZY_ATTRS:
        value = _attr(tag, name)
        if value:
            return value
    for raw in re.findall(r'(?:srcset|data-srcset)\s*=\s*["\']([^"\']+)["\']', tag, re.I):
        parts = [p.strip().split(" ")[0] for p in raw.split(",") if p.strip()]
        if parts:
            return parts[-1]
    return ""


def _dims(tag: str) -> tuple[int, int]:
    width = _attr(tag, "width")
    height = _attr(tag, "height")
    w = int(width) if width.isdigit() else 0
    h = int(height) if height.isdigit() else 0
    for dim in re.findall(r"[?&/](\d{2,4})[x/](\d{2,4})(?![0-9])", _img_source(tag).lower()):
        w = w or int(dim[0])
        h = h or int(dim[1])
    return w, h


def is_chrome(url: str, tag: str = "") -> bool:
    """True for logos, icons, banners, placeholders and other site furniture."""
    lower = (url or "").lower().split("?")[0]
    if not lower or lower.startswith(("data:", "javascript:")):
        return True
    name = lower.rsplit("/", 1)[-1]
    if CHROME_PATH.search(lower) or "graphics" in lower.split("/"):
        return True
    # Word-bounded: `pairing.jpg` is not a "pair icon", `privacy` not "avatar".
    if re.search(r"(?:^|[^a-z])(" + "|".join(CHROME_WORDS) + r")s?(?![a-z])", name):
        return True
    if tag:
        alt = (_attr(tag, "alt") + " " + _attr(tag, "class") + " " + _attr(tag, "id")).lower()
        if re.search(r"\b(logo|banner|avatar|icon|sprite|author)\b", alt):
            return True
    return False


def dynamic_image_urls(tag: str) -> list[str]:
    """URLs inside a `data-a-dynamic-image` JSON map (keys are the real URLs)."""
    out: list[str] = []
    for name in DYNAMIC_IMAGE_ATTRS:
        raw = _attr(tag, name)
        if not raw:
            continue
        try:
            mapping = json.loads(html.unescape(raw))
        except ValueError:
            out.extend(re.findall(r"https?://[^\"'\\s]+?\.(?:jpe?g|png|webp)", html.unescape(raw)))
            continue
        if isinstance(mapping, dict):
            out.extend(str(key) for key in mapping)
    return out



def tiny(tag: str, url: str = "") -> bool:
    """True when the tag (or the URL) states a thumbnail-sized rendition."""
    tag_text = tag if isinstance(tag, str) and "<" in tag else ""
    w, h = _dims(tag_text) if tag_text else (0, 0)
    if w and h and (w < 120 or h < 120):
        return True
    sizes = re.findall(r"[?&](?:width|w|height|h)=(\d+)", url or "", re.I)
    return bool(sizes) and min(int(s) for s in sizes) < 120


def _collect_ranked(page: str, page_url: str) -> list[str]:
    """Fallback artwork ranked by evidence: an ISBN-named file first, then size.

    A shop's own cover file is usually named after the ISBN (`…/978…-s.jpg`) and
    is the largest genuine <img> on the page; site banners and icons are rarely
    either. Only same-site artwork is considered.
    """
    scored: list[tuple[tuple[int, int], str]] = []
    for tag in IMG_RE.findall(page)[:600]:
        source = _img_source(tag)
        if not source or is_chrome(source, tag) or tiny(tag, source):
            continue
        if not same_site(source, page_url):
            continue
        named = imgs_named_isbn(source)
        w, h = _dims(tag)
        area = w * h if w and h else 0
        scored.append(((0 if named else 1, -area), source))
    scored.sort(key=lambda item: item[0])
    return [url for _, url in scored]


def imgs_named_isbn(url: str) -> bool:
    """True when the artwork filename itself states a valid ISBN."""
    return bool(isbns_in(urllib.parse.unquote(url or "")))


def main_product_images(page: str) -> list[str]:
    """Cover-shaped artwork inside the product gallery / zoom elements.

    Three sources, in order: URLs held in a gallery container's data attribute
    (Amazon's `landingImage`), `<img>` tags whose id/class/alt names the product
    gallery, and finally any `data-*-image` map on the page.
    """
    ranked: list[str] = []
    seen: set[str] = set()

    def add(url: str) -> None:
        if url and url not in seen and not is_chrome(url):
            seen.add(url)
            ranked.append(url)

    for tag in MAIN_BLOCK_RE.findall(page)[:40]:
        dynamic = dynamic_image_urls(tag)
        for url in dynamic:
            add(url)
        if not dynamic:
            add(_img_source(tag))

    for tag in IMG_RE.findall(page)[:600]:
        context = _attr(tag, "class") + " " + _attr(tag, "id")
        if not MAIN_CONTEXT.search(context):
            continue
        source = _img_source(tag)
        if source and not tiny(tag, source):
            add(source)
    return ranked


def other_cover_images(page: str, page_url: str = "") -> list[str]:
    """Remaining same-site artwork, best evidence first (last resort only).

    Artwork served from a *different* site than the product page is skipped: on
    a shop page those are banners, icons and partner tiles, not the book.
    """
    return _collect_ranked(page, page_url)



def same_site(candidate: str, page_url: str) -> bool:
    """True when the artwork lives on the product page's own site (or a CDN)."""
    page_host = (urlsplit(page_url).hostname or "").lower()
    host = (urlsplit(candidate).hostname or "").lower()
    if not page_host or not host:
        return True
    if host == page_host:
        return True
    a, b = page_host.split("."), host.split(".")
    return a[-2:] == b[-2:]



# ---------------------------------------------------------------------------
# Phase 4 - prove the artwork belongs to this book
# ---------------------------------------------------------------------------

def title_verdict(book_title: str, page_titles: list[str]) -> tuple[float, str]:
    """Best title similarity the page offers, and the title that produced it."""
    best, best_title = 0.0, ""
    for title in page_titles:
        score = title_similarity(book_title, title)
        if score > best:
            best, best_title = score, title
    return best, best_title


def author_verdict(book_author: str, page_authors: list[str]) -> str:
    """`agree` / `differ` / `unknown` for the author field."""
    from app.services.cover_import.matching import author_matches

    if not page_authors:
        return "unknown"
    verdict = "differ"
    for author in page_authors:
        result = author_matches(book_author, author)
        if result is True:
            return "agree"
        if result is None:
            verdict = "unknown"
    return verdict


def publisher_verdict(book_publisher: str, page_publishers: list[str]) -> str:
    if not page_publishers:
        return "unknown"
    verdict = "unknown"
    for publisher in page_publishers:
        kind = classify_publisher(book_publisher, publisher).kind
        if kind in ("same", "imprint", "distributor"):
            return "agree"
        if kind == "conflict":
            verdict = "differ"
    return verdict


def year_verdict(book_year: str, page_years: list[str]) -> str:
    from app.services.cover_import.matching import extract_year

    stock = extract_year(book_year)
    found = [y for y in (extract_year(value) for value in page_years) if y]
    if not stock or not found:
        return "unknown"
    return "agree" if min(abs(stock - y) for y in found) <= 1 else "differ"


def edition_of(title: str) -> Optional[int]:
    from app.services.cover_import.matching import extract_edition

    return extract_edition(title)


def verify_book(row: dict[str, Any], page: dict[str, Any] | None, image_url: str) -> dict[str, Any]:
    """Decide whether the page (or bare artwork) is this exact book.

    Returns `{"evidence", "matched", "reason", "fields"}`. Evidence that proves
    the book: an ISBN the page declares, an ISBN printed on the page, an ISBN in
    the artwork filename. Everything else is a contradiction (reject) or
    `manual_review`.
    """
    isbn = row["isbn"]
    wanted = isbn_variants(isbn)
    fields: dict[str, Any] = {}

    named_in_url, url_isbns = names_our_isbn(image_url or "", isbn)
    fields["artwork_isbn"] = sorted(url_isbns)[:3]

    if page is None:  # a direct image URL: nothing to read but the filename
        if named_in_url:
            return {"evidence": ISBN_FILENAME, "matched": True, "fields": fields,
                    "reason": f"artwork filename states ISBN {isbn}"}
        return {"evidence": "", "matched": False, "fields": fields,
                "reason": "a bare image URL carries no ISBN, so the book cannot be proven "
                          "from it (an image host publishes no title or author)"}

    declared = isbn_variants(*page["isbns"])
    printed = isbn_variants(*page["page_isbns"])
    best, best_title = title_verdict(row["title"], page["titles"])
    fields.update(
        page_isbns=sorted(declared | printed)[:4],
        title_similarity=round(best, 3),
        page_title=best_title[:160],
        author=author_verdict(row["author"], page["authors"]),
        publisher=publisher_verdict(row["publisher"], page["publishers"]),
        year=year_verdict(row["year"], page["years"]),
    )

    if wanted & declared:
        evidence, matched = ISBN_EXACT, True
        reason = f"page declares ISBN {sorted(wanted & declared)[0]}"
    elif wanted & printed:
        evidence, matched = ISBN_PAGE, True
        reason = f"ISBN {sorted(wanted & printed)[0]} is printed on the page"
    elif declared or printed:
        others = sorted(declared | printed)
        return {"evidence": "", "matched": False, "fields": fields,
                "reason": "the page lists ISBN " + ", ".join(others[:3]) +
                          f", not {isbn} - a different edition or book"}
    else:
        evidence, matched = "", False
        reason = "the page publishes no ISBN"

    # A stated edition must not contradict the sheet when the ISBN is not exact.
    if evidence != ISBN_EXACT and page["titles"]:
        stock_edition = edition_of(row["title"])
        page_editions = {e for e in (edition_of(t) for t in page["titles"]) if e}
        if stock_edition and page_editions and stock_edition not in page_editions:
            fields["edition"] = f"{stock_edition} vs {sorted(page_editions)}"
            return {"evidence": evidence, "matched": False, "fields": fields,
                    "reason": f"edition differs (sheet says {stock_edition}, page says "
                              f"{sorted(page_editions)})"}

    if matched:
        return {"evidence": evidence, "matched": True, "fields": fields, "reason": reason}

    # No ISBN published: title + author must agree independently.
    author = fields["author"]
    if best >= 0.9 and author == "agree":
        return {"evidence": TITLE_EVIDENCE, "matched": True, "fields": fields,
                "reason": f"no ISBN published; title agrees ({best:.0%}) and the author matches "
                          f"(page title: {best_title[:80]})"}
    if best >= 0.85:
        return {"evidence": "", "matched": False, "fields": fields,
                "reason": f"no ISBN published; title matches {best:.0%} but the author is "
                          f"{author} - not enough evidence to identify the book"}
    return {"evidence": "", "matched": False, "fields": fields,
            "reason": f"no ISBN published and the title only matches {best:.0%} "
                      f"(page title: {best_title[:60]})"}


# ---------------------------------------------------------------------------
# Phases 3-5 for one row
# ---------------------------------------------------------------------------

def candidate_urls(page: dict[str, Any], page_url: str) -> list[tuple[str, str]]:
    """(group, absolute URL) in the required order of preference."""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for group in ("jsonld", "og", "main", "other"):
        for raw in page["images"].get(group) or []:
            url = urllib.parse.urljoin(page_url, raw)
            if url in seen or is_chrome(url):
                continue
            seen.add(url)
            out.append((group, url))
    return out


def blank_record(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "row": row["row"],
        "code": row["code"],
        "isbn": row["isbn"],
        "title": row["title"],
        "author": row["author"],
        "publisher": row["publisher"],
        "year": row["year"],
        "link": row["link"],
        "link_kind": row["link_kind"],
        "link_host": row["link_host"],
        "book_id": row.get("book_id"),
        "book_title": row.get("book_title"),
        "book_isbn": row.get("book_isbn"),
        "book_sku": row.get("book_sku"),
        "previous_cover_url": row.get("book_cover_url"),
        "previous_cover_source": row.get("book_cover_source"),
        "status": "",
        "reason": "",
        "evidence": "",
        "match": {},
        "image_url": "",
        "image_group": "",
        "image_http": None,
        "image_content_type": "",
        "image_width": None,
        "image_height": None,
        "image_aspect": None,
        "image_bytes": None,
        "image_sha1": "",
        "validation": "",
        "object_key": "",
        "page_url": "",
        "full_sha256": "",
        "retryable": False,
    }


def object_key_for(row: dict[str, Any]) -> str:
    """`{CODE}_{ISBN}_client` - the bucket adds the extension (upload_cover_object)."""
    code = re.sub(r"[^A-Za-z0-9\-]+", "-", (row.get("code") or "book").upper()).strip("-")
    isbn = row.get("isbn") or row.get("book_isbn") or ""
    return f"{code}_{isbn}_client"


async def validate_row(
    client: httpx.AsyncClient,
    pacer: Pacer,
    row: dict[str, Any],
    protected: set[str],
) -> dict[str, Any]:
    """Validate one manifest row. Never raises; always returns a record."""
    record = blank_record(row)

    # --- Phase 2: never touch a cover the Amazon automation applied --------
    if row.get("book_id") and row["book_id"] in protected:
        record.update(status="protected",
                      reason="the Amazon cover automation already updated this book's cover "
                             "and production still holds that exact upload")
        return record

    # --- Structural skips --------------------------------------------------
    if not row["link"]:
        record.update(status="no_link", reason="the sheet has no WEB LINK for this row")
        return record
    if row["link_kind"] == "internal":
        record.update(status="internal",
                      reason="WEB LINK points at our own storefront page, which is not a "
                             "cover source")
        return record
    if not row.get("book_id"):
        record.update(status="not_in_prod", reason=row.get("match_note") or
                      f"no production book carries ISBN {row['isbn']} / CODE {row['code']}")
        return record
    if not row["isbn"] or not row.get("isbn_valid"):
        record.update(status="bad_isbn",
                      reason=f"the sheet's ISBN {row['isbn_raw']!r} fails the ISBN check digit, "
                             "so no page can be verified against it")
        return record

    # --- Phase 3: visit the exact URL from the sheet -----------------------
    first = await fetch(client, pacer, row["link"])
    if not first.ok and not first.is_image:
        record.update(status="link_unavailable",
                      reason=blocked_reason(first) or f"HTTP {first.status}",
                      image_http=first.status,
                      retryable=first.status in (0, 408, 429, 500, 502, 503, 504, 520, 522))
        return record

    page: Optional[dict[str, Any]] = None
    page_url = first.final
    if first.is_image:  # the link is the artwork itself
        record["page_url"] = first.final
        options = [("direct", first.final)]
        bodies = {first.final: first}
    else:
        challenge = blocked_reason(first)
        if challenge:
            record.update(status="link_unavailable", reason=challenge, image_http=first.status)
            return record
        page = parse_page(first.text, first.final)
        record["page_url"] = first.final
        options = candidate_urls(page, first.final)
        bodies = {}
    return await _decide(client, pacer, row, record, page, options, bodies)


# How many artwork candidates one page may offer before we stop trying.
MAX_IMAGE_TRIES = 6
# Google Books serves the very same artwork at several renditions: their own
# page links `zoom=1` (a 128px thumbnail) and `zoom=5` (the same file). Asking
# that same URL for `zoom=4` yields the identical cover much larger. This is not
# a search for another source - it is the supplied page's own image URL.
GOOGLE_ZOOM_RENDITIONS = ("4", "3")
GOOGLE_ARTWORK = re.compile(r"books\.google\.[a-z.]+/books/content\?id=([A-Za-z0-9_-]+)", re.I)


def google_zoom(start: int = 4, stop: int = 2) -> list[str]:
    """`zoom=4, 3, 2` - larger renditions first, the page's own thumbnail last."""
    out: list[str] = []
    zoom = start
    while zoom >= stop:
        out.append(str(zoom))
        zoom -= 1
    return out


def zoom_renditions(url: str, zooms: Optional[list[str]] = None) -> list[str]:
    """Larger renditions of a Google Books cover URL (same id, same artwork).

    Google signs the `imgtk` ticket for one specific size, so the signature is
    dropped for a larger rendition - the `id` still identifies the same volume
    and the result is validated and ISBN-verified like any other artwork.
    """
    if not GOOGLE_ARTWORK.search(url):
        return []
    base = re.sub(r"([?&])imgtk=[^&]*", "", url)
    out: list[str] = []
    for zoom in zooms or GOOGLE_ZOOM_RENDITIONS:
        if re.search(r"[?&]zoom=", base):
            candidate = re.sub(r"([?&]zoom=)[0-9]+", rf"\g<1>{zoom}", base)
        else:
            candidate = f"{base}&zoom={zoom}"
        if candidate != url and candidate not in out:
            out.append(candidate)
    return out


def cover_sized(image: CoverImage) -> bool:
    """At least 150x200px - the same floor `validate_cover` uses for covers."""
    return image.width >= 150 and image.height >= 200


def decode_size(data: bytes) -> Optional[CoverImage]:
    """Dimensions of a thumbnail that `validate_cover` refuses (for renditions)."""
    import io as _io

    from PIL import Image as _Image

    try:
        with _Image.open(_io.BytesIO(data)) as img:
            img.load()
            return CoverImage(
                data=data,
                content_type="image/jpeg",
                width=img.size[0],
                height=img.size[1],
                temperature=0.5,
            )
    except Exception:  # noqa: BLE001
        return None


def image_shape_ok(image: CoverImage) -> tuple[bool, str]:
    """Cover-shape sanity beyond `validate_cover` (which already enforces 0.45-1.05).

    A landscape image is inspected rather than discarded: it is accepted only
    when it is still an upright rectangle a cover can plausibly be; a wide
    banner or a strip is recorded with the reason it was refused.
    """
    aspect = image.width / image.height if image.height else 0
    if 0.45 <= aspect <= 1.05:
        return True, f"{image.width}x{image.height}px, cover-shaped (ratio {aspect:.2f})"
    if aspect > 1.6:
        return False, f"{image.width}x{image.height}px is a wide banner shape (ratio {aspect:.2f})"
    return False, f"{image.width}x{image.height}px is not cover-shaped (ratio {aspect:.2f})"


async def _download(
    client: httpx.AsyncClient, pacer: Pacer, url: str, referer: str, bodies: dict
) -> Fetched:
    if url in bodies:
        return bodies[url]
    return await fetch(client, pacer, url, referer=referer)


async def best_rendition(
    client: httpx.AsyncClient,
    pacer: Pacer,
    url: str,
    body: Fetched,
    validated: Optional[CoverImage],
    referer: str,
    bodies: dict,
) -> Optional[tuple[Fetched, CoverImage, str]]:
    """A larger rendition of the *same* artwork when the first one is a thumbnail.

    Google Books publishes one cover file at several `zoom` sizes; the page's own
    share image is the smallest of them. Requesting the same URL larger is not a
    new source, so it is allowed - and the result is still validated in full.

    `validated` is None when `validate_cover` refused the first download (a
    128px thumbnail); its dimensions are only needed to decide whether a bigger
    rendition can help.
    """
    if validated is None:
        validated = decode_size(body.body)
        if validated is None:
            return None
    if cover_sized(validated) and image_shape_ok(validated)[0]:
        return None
    for larger in zoom_renditions(url, google_zoom(4, 1)):
        bigger = await _download(client, pacer, larger, referer, bodies)
        if not bigger.ok or not bigger.is_image:
            continue
        try:
            retried = validate_cover(bigger.body, larger)
        except ImageRejected:
            continue
        if not cover_sized(retried) or not image_shape_ok(retried)[0]:
            continue
        return bigger, retried, larger
    return None


async def _decide(
    client: httpx.AsyncClient,
    pacer: Pacer,
    row: dict[str, Any],
    record: dict[str, Any],
    page: Optional[dict[str, Any]],
    options: list[tuple[str, str]],
    bodies: dict[str, Fetched],
) -> dict[str, Any]:
    """Prove the book, then download and validate its artwork."""
    referer = record.get("page_url") or row["link"]

    if not options:
        record.update(status="manual_review",
                      reason="the page offers no identifiable cover image")
        if page is not None:
            verdict = verify_book(row, page, "")
            record["match"] = verdict["fields"]
            record["evidence"] = verdict["evidence"]
        return record

    # The page's own bibliographic evidence is what proves the book for every
    # artwork it offers; a filename ISBN is additional corroboration only.
    page_verdict = verify_book(row, page, "") if page is not None else None
    if page_verdict is not None:
        record["match"] = page_verdict["fields"]
        if not page_verdict["matched"] and not page_verdict["evidence"]:
            # Distinguish "a different book is named" from "nothing is provable".
            status = "isbn_mismatch" if "lists ISBN" in page_verdict["reason"] else "manual_review"
            if "edition differs" in page_verdict["reason"]:
                status = "metadata_conflict"
            if "publishes no ISBN" in page_verdict["reason"]:
                status = "manual_review"
            record.update(status=status, reason=page_verdict["reason"])
            return record

    first_failure = ""
    first_rejection = ""
    tried = 0
    for group, url in options:
        if tried >= MAX_IMAGE_TRIES:
            break
        tried += 1
        verdict = verify_book(row, page, url)
        if not verdict["matched"]:
            first_failure = first_failure or verdict["reason"]
            continue
        image = await _download(client, pacer, url, referer, bodies)
        if not image.ok or not image.is_image:
            first_failure = first_failure or (
                f"artwork answered HTTP {image.status} ({image.content_type or 'no type'})"
            )
            continue
        record["image_http"] = image.status
        try:
            validated = validate_cover(image.body, url)
        except ImageRejected as exc:
            # A thumbnail rendition of the page's own artwork is recoverable: ask
            # for the same image at a larger rendition before recording a failure.
            bigger = await best_rendition(client, pacer, url, image, None, referer, bodies)
            if bigger is None:
                first_rejection = first_rejection or str(exc)
                record["validation"] = f"rejected: {exc}"
                continue
            image, validated, url = bigger
        shape_ok, shape_note = image_shape_ok(validated)
        record["validation"] = ("ok: " + shape_note)
        if not shape_ok or not cover_sized(validated):
            reason_text = (
                shape_note if not shape_ok
                else f"{validated.width}x{validated.height}px is below the 150x200px minimum"
            )
            first_rejection = first_rejection or reason_text
            record["validation"] = "rejected: " + reason_text
            # The page may publish the same artwork at a larger rendition.
            bigger = await best_rendition(client, pacer, url, image, validated, referer, bodies)
            if bigger is None:
                continue
            image, validated, url = bigger
            shape_note = image_shape_ok(validated)[1]
            record["validation"] = "ok: " + shape_note
        record.update(
            image_url=image.final or url,
            image_group=group,
            image_content_type=validated.content_type,
            image_width=validated.width,
            image_height=validated.height,
            image_aspect=validated.aspect,
            image_bytes=validated.bytes,
            image_sha1=hashlib.sha1(image.body).hexdigest(),
            full_sha256=hashlib.sha256(image.body).hexdigest(),
            evidence=verdict["evidence"],
            match=verdict["fields"],
            object_key=object_key_for(row),
            reason=verdict["reason"] + f"; artwork found via {group}; {shape_note}",
        )
        if verdict["evidence"] == TITLE_EVIDENCE:
            record["status"] = "manual_review"
            record["reason"] += " - no ISBN on the page, so a person must confirm the cover"
            return record
        record["status"] = "ready"
        return record


    if first_rejection:
        record.update(status="image_rejected", reason=first_rejection)
    elif "lists ISBN" in first_failure:
        record["status"] = "isbn_mismatch"
        record["reason"] = first_failure
    else:
        record.update(status="manual_review", reason=first_failure or "no usable cover artwork")
    return record


# ---------------------------------------------------------------------------
# Running the plan
# ---------------------------------------------------------------------------

DONE = {"ready", "same_cover", "protected", "no_link", "internal", "not_in_prod",
        "bad_isbn", "isbn_mismatch", "metadata_conflict", "image_rejected", "applied"}


def load_json(path: Path) -> dict[str, Any]:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            return {}
    return {}


def write_plan(rows: list[dict[str, Any]], results: dict[int, dict[str, Any]],
               protected: int, meta: dict[str, Any]) -> None:
    ordered = [results[key] for key in sorted(results)]
    counts = collections.Counter(r["status"] for r in ordered)
    payload = {
        **meta,
        "total_excel_rows": len(rows),
        "rows_reached": len(ordered),
        "protected_books": protected,
        "status_counts": dict(counts.most_common()),
        "ready_rows": [r["row"] for r in ordered if r["status"] == "ready"],
        "rows": ordered,
    }
    PLAN.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")


async def main(args: argparse.Namespace) -> int:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    protection = json.loads(PROTECTION.read_text(encoding="utf-8"))
    protected = set(protection.get("protected_book_ids") or [])
    rows = manifest["rows"]

    queue = [r for r in rows if not args.only or r["code"] in
             {c.strip().upper() for c in args.only.split(",") if c.strip()}]
    previous = {int(k): v for k, v in (load_json(PLAN).get("rows_by_line") or {}).items()}
    for record in load_json(PLAN).get("rows", []):
        previous[record["row"]] = record
    todo = [
        r for r in queue
        if not (args.resume and previous.get(r["row"], {}).get("status") in DONE)
    ]
    if args.limit:
        todo = todo[: args.limit]
    print(f"workbook rows    : {len(rows)}")
    print(f"amazon-protected : {len(protected)} books (none of this sheet: "
          f"{len(protection.get('workbook_rows_that_are_protected') or [])})")
    print(f"rows to visit    : {len(queue)}  (todo {len(todo)})")

    results: dict[int, dict[str, Any]] = dict(previous)
    # Enrich each row with its production record, read live (never cached).
    headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}
    started = time.time()
    async with httpx.AsyncClient(timeout=httpx.Timeout(45.0, connect=10.0)) as client:
        async with httpx.AsyncClient(timeout=60, headers=headers) as api:
            store = Store(api)
            live_cache: dict[str, dict[str, Any]] = {}
            pacer = Pacer(args.delay)
            for index, row in enumerate(todo, 1):
                enriched = dict(row)
                if row.get("book_id"):
                    if row["book_id"] not in live_cache:
                        live = await store.get_live_cover(row["book_id"]) or {}
                        live_cache[row["book_id"]] = live
                    live = live_cache[row["book_id"]]
                    metadata = live.get("metadata") if isinstance(live.get("metadata"), dict) else {}
                    enriched.update(
                        book_title=live.get("title"),
                        book_isbn=live.get("isbn") or live.get("isbn13"),
                        book_sku=(metadata or {}).get("sku"),
                        book_cover_url=live.get("cover_image_url"),
                        book_cover_source=live.get("cover_source"),
                    )
                try:
                    record = await validate_row(client, pacer, enriched, protected)
                except Exception as exc:  # noqa: BLE001 - one row must not stop the run
                    record = blank_record(enriched)
                    record.update(status="error", reason=f"{type(exc).__name__}: {exc}")
                results[row["row"]] = record
                print(f"  [{index}/{len(todo)}] {record['code']:8s} {record['status']:18s} "
                      f"{str(record['reason'])[:90]}", flush=True)
                if index % args.checkpoint_every == 0:
                    write_plan(rows, results, len(protected), {"file": manifest["summary"]["file"]})
                    print(f"  checkpoint ({index}/{len(todo)})", flush=True)

    write_plan(rows, results, len(protected), {"file": manifest["summary"]["file"]})
    counts = collections.Counter(r["status"] for r in results.values())
    print("\nstatus counts:", dict(counts.most_common()))
    print(f"elapsed {time.time() - started:.0f}s   written: {PLAN}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--only", default="", help="comma-separated CODEs")
    parser.add_argument("--resume", action="store_true", help="skip rows already decided")
    parser.add_argument("--delay", type=float, default=REQUEST_DELAY,
                        help="seconds between requests to the same host")
    parser.add_argument("--checkpoint-every", type=int, default=10)
    raise SystemExit(asyncio.run(main(parser.parse_args())))








