"""Validate the client's WEB LINK for every candidate row (Steps 3-4).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.validate_client_cover_links --limit 5
    .venv\\Scripts\\python.exe -m scripts.validate_client_cover_links --resume --checkpoint-every 25

Read-only against production: it downloads images into memory, validates them
with the project's own rules (`cover_import.images.validate_cover` plus the
strict ISBN/title gate), and records a decision per row. Nothing is uploaded and
`books` is never written here - `apply_client_cover_links` does that after the
plan has been reviewed.

Decision per row (`status`):

    ready          a validated cover, ISBN confirmed, book matched -> Group A
    no_link        no WEB LINK                                     -> Group C
    internal       link points at our own storefront page          -> Group C
    not_in_prod    no production book for this ISBN/CODE           -> Group C
    bad_isbn       missing / invalid ISBN on the CSV line          -> Group C
    broken_link    HTTP error, timeout or non-image for an image link -> Group C
    wrong_book     the page/image does not carry this book's ISBN  -> Group C
    unverified     ISBN could not be confirmed from the page       -> Group C
    rejected_image image failed validation (small/thumbnail/blank) -> Group C
    excluded       cover applied by the Amazon automation          -> Group B

Checkpoints make the run resumable: rerun with `--resume` to continue.
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import html
import io
import json
import re
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.images import ImageRejected, validate_cover
from app.services.cover_import.matching import InventoryBook, ProductListing, compare
from app.services.cover_import.title_match import norm_text, title_similarity

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / "docs" / ".client-excel-profile.json"
EXCLUSIONS = ROOT / "docs" / ".amazon-cover-exclusions.json"
PLAN = ROOT / "docs" / ".client-cover-plan.json"

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
HEADERS = {"User-Agent": UA, "Accept": "image/*,text/html;q=0.9,*/*;q=0.8"}

# How strongly the page has to prove the ISBN before a cover may be written.
EVIDENCE_OK = {"isbn-exact", "isbn-page", "title-product-page"}


def isbn_variants(*values: Optional[str]) -> set[str]:
    """ISBN-13 <-> ISBN-10 forms, the way `matching.isbn_variants` does it."""
    out: set[str] = set()
    for value in values or ():
        text = re.sub(r"[^0-9Xx]", "", value or "").upper()
        if len(text) == 13 and text.isdigit():
            out.add(text)
            out.add(_isbn10_from_13(text))
        elif len(text) == 10 and _isbn10_valid(text):
            out.add(text)
            out.add(_isbn13_from_10(text))
    return {v for v in out if v}


def plausible_isbn(value: str) -> bool:
    """A real ISBN-13 has a valid 978/979 check digit and is not a placeholder
    like 0123456789 or 0000000000867 (seen in shop catalogue templates)."""
    text = re.sub(r"[^0-9Xx]", "", value or "")
    if len(text) == 13:
        if not text.isdigit() or text[:3] not in ("978", "979"):
            return False
        total = sum((1 if i % 2 == 0 else 3) * int(d) for i, d in enumerate(text[:12]))
        return (10 - total % 10) % 10 == int(text[12])
    return len(text) == 10 and _isbn10_valid(text.upper())


def _isbn10_from_13(isbn13: str) -> str:
    body = isbn13[3:12]
    total = sum((1 if i % 2 == 0 else 3) * int(d) for i, d in enumerate(body))
    check = (10 - total % 10) % 10
    return body + ("X" if check == 10 else str(check))


def _isbn13_from_10(isbn10: str) -> str:
    body = "978" + isbn10[:9]
    total = sum((1 if i % 2 == 0 else 3) * int(d) for i, d in enumerate(body))
    return body + str((10 - total % 10) % 10)


def _isbn10_valid(isbn10: str) -> bool:
    if len(isbn10) != 10 or not isbn10[:9].isdigit():
        return False
    total = sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(isbn10))
    return total % 11 == 0


def isbns_named_in(url: str) -> set[str]:
    """ISBNs a URL names: 13-digit runs and valid ISBN-10 runs that stand alone
    as their own token. Only runs with a valid check digit count, so a random id
    (a Facebook post number, a product id) is not mistaken for an ISBN."""
    named: set[str] = set()
    for run in re.findall(r"(?<![\d])(\d{13})(?![\d])", url or ""):
        if plausible_isbn(run):
            named |= isbn_variants(run)
    for run in re.findall(r"(?<![\d])(\d{9}[\dXx])(?![\d])", url or ""):
        if plausible_isbn(run.upper()):
            named |= isbn_variants(run.upper())
    return named


def names_our_isbn(url: str, isbn: Optional[str]) -> tuple[bool, set[str]]:
    """(True, matched) when the URL names this book's ISBN in either form."""
    wanted = isbn_variants(isbn)
    named = isbns_named_in(url)
    return bool(wanted & named), named


# ---------------------------------------------------------------------------
# Product-page parsing (JSON-LD first, then OpenGraph/Twitter, then the markup)
# ---------------------------------------------------------------------------

LD_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.I | re.S
)
META_RE = re.compile(r"<meta\b[^>]*>", re.I)


def _meta_map(page: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for tag in META_RE.findall(page):
        key = re.search(r'(?:property|name|itemprop)=["\']([^"\']+)["\']', tag, re.I)
        value = re.search(r'content=["\']([^"\']*)["\']', tag, re.I)
        if key and value:
            found.setdefault(key.group(1).strip().lower(), html.unescape(value.group(1).strip()))
    return found


def _ld_objects(page: str) -> list[dict[str, Any]]:
    objects: list[dict[str, Any]] = []
    for raw in LD_RE.findall(page):
        try:
            data = json.loads(raw.strip())
        except ValueError:
            continue
        stack = data if isinstance(data, list) else [data]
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


def _ld_image(node: dict[str, Any]) -> str:
    image = node.get("image")
    if isinstance(image, str):
        return image
    if isinstance(image, dict):
        return str(image.get("url") or image.get("contentUrl") or "")
    if isinstance(image, list):
        for entry in image:
            found = _ld_image({"image": entry})
            if found:
                return found
    return ""


def parse_product_page(page: str) -> dict[str, Any]:
    """Everything the page says about the book, plus its best cover image URL."""
    meta = _meta_map(page)
    objects = _ld_objects(page)

    isbns: set[str] = set()
    titles: list[str] = []
    authors: list[str] = []
    publishers: list[str] = []
    images: list[str] = []
    types: set[str] = set()
    for node in objects:
        kind = node.get("@type")
        for name in kind if isinstance(kind, list) else [kind]:
            if isinstance(name, str):
                types.add(name.lower())
        for key in ("isbn", "gtin13", "gtin", "sku", "productID", "mpn"):
            value = node.get(key)
            for candidate in value if isinstance(value, list) else [value]:
                text = re.sub(r"[^0-9Xx]", "", str(candidate or ""))
                if len(text) in (10, 13):
                    isbns.add(text)
        if node.get("name"):
            titles.append(str(node["name"]))
        raw_author = node.get("author")
        for author in raw_author if isinstance(raw_author, list) else [raw_author]:
            if isinstance(author, dict) and author.get("name"):
                authors.append(str(author["name"]))
            elif isinstance(author, str):
                authors.append(author)
        raw_pub = node.get("publisher")
        for publisher in raw_pub if isinstance(raw_pub, list) else [raw_pub]:
            if isinstance(publisher, dict) and publisher.get("name"):
                publishers.append(str(publisher["name"]))
            elif isinstance(publisher, str):
                publishers.append(publisher)
        found_image = _ld_image(node)
        if found_image:
            images.append(found_image)

    # Meta tags: og:image is the artwork a shop uses for its own share card.
    for key in ("og:image:secure_url", "og:image", "twitter:image", "twitter:image:src"):
        if meta.get(key):
            images.append(meta[key])
    if meta.get("og:title"):
        titles.append(meta["og:title"])
    if meta.get("book:author"):
        authors.append(meta["book:author"])

    # Any ISBN printed in the page body (product spec tables, breadcrumbs).
    # Only plausible ISBNs are kept: template placeholders (0123456789,
    # 0000000000867) would otherwise look like a contradictory edition.
    page_isbns = {
        text
        for raw in re.findall(r"(?:97[89][\d\s\-]{10,17}\d|(?<![\d])[\d\s\-]{9,14}[\dXx])", page)
        for text in [re.sub(r"[^0-9Xx]", "", raw)]
        if len(text) in (10, 13) and plausible_isbn(text)
    }
    return {
        "meta": meta,
        "isbns": isbns,
        "page_isbns": page_isbns,
        "titles": [t for t in titles if t],
        "authors": [a for a in authors if a],
        "publishers": [p for p in publishers if p],
        "images": [i for i in images if i],
        "types": types,
    }


def best_image_from_markup(page: str, base: str) -> str:
    """Best cover-like <img> when the page declares no og:image / JSON-LD image.

    Ranked by evidence, not by raw pixel width: a wide footer banner
    (1034x40) is bigger than a 188x269 cover but is not artwork. A candidate is
    preferred when it is cover-shaped (0.45-1.05), sits in a content folder and
    names an ISBN; size only breaks ties.
    """
    best, best_key = "", (9, 9, 9, 0)
    for tag in re.findall(r"<img\b[^>]*>", page, re.I)[:400]:
        src = re.search(r'(?:data-zoom-image|data-old-hires|data-src|src)=["\']([^"\']+)["\']', tag, re.I)
        if not src:
            continue
        candidate = html.unescape(src.group(1).strip())
        lower = candidate.lower()
        if lower.startswith("data:") or not re.search(r"\.(jpe?g|png|webp)", lower):
            continue
        if any(word in lower for word in ("logo", "icon", "sprite", "banner", "placeholder")):
            continue
        width = re.search(r'\bwidth=["\']?(\d+)', tag, re.I)
        height = re.search(r'\bheight=["\']?(\d+)', tag, re.I)
        w = int(width.group(1)) if width else 0
        h = int(height.group(1)) if height else 0
        for dim in re.findall(r"[?&/](\d{2,4})[x/](\d{2,4})", lower):
            w = w or int(dim[0])
            h = h or int(dim[1])
        shape = 0 if (w and h and 0.45 <= w / h <= 1.05) else (1 if w and h else 2)
        chrome = 1 if re.search(r"/(graphics?|theme|ui|layout)/", lower) else 0
        named = 0 if re.search(r"(?:97[89])\d{10}", lower) else 1
        area = w * h
        key = (shape, chrome, named, -area)
        if key < best_key:
            best, best_key = urllib.parse.urljoin(base, candidate), key
    return best


def _image_sort_key(url: str) -> tuple:
    """Rank page images: an artwork naming an ISBN 13 wins; then og:image; then
    anything under a content folder. Generic site chrome (graphics/logo/footer)
    sorts last so a footer strip can never win over the book's own artwork."""
    lower = url.lower()
    chrome = bool(re.search(r"/(graphics?|ui|theme|layout|nav|footer|header|social)/", lower))
    return (
        0 if re.search(r"(?:97[89])\d{10}", lower) else 1,
        chrome,
        0 if "og" in lower else 1,
        0 if re.search(r"/(cdn|images?|media|uploads?|products?|files?|titleimgs)/", lower) else 1,
    )


def cover_candidates(page: dict[str, Any], page_url: str, markup_image: str) -> list[str]:
    """Every image URL worth trying, best first (deduplicated, absolute)."""
    ranked = sorted(
        (urllib.parse.urljoin(page_url, url) for url in page["images"]),
        key=_image_sort_key,
    )
    if markup_image:
        ranked = sorted(ranked + [markup_image], key=_image_sort_key)
    seen: set[str] = set()
    out: list[str] = []
    for url in ranked:
        if url and url not in seen:
            seen.add(url)
            out.append(url)
    return out


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------

class Fetched:
    """One HTTP result: status, content type and (text or bytes) body."""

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


async def fetch(client: httpx.AsyncClient, url: str, referer: str = "") -> Fetched:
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


# ---------------------------------------------------------------------------
# One row
# ---------------------------------------------------------------------------

def decide_identity(
    row: dict[str, Any], page: Optional[dict[str, Any]], image_only: bool
) -> tuple[str, str]:
    """(evidence, detail). `evidence` names how the source proves the book."""
    wanted = isbn_variants(row.get("isbn"))
    if image_only:
        # A bare image carries no ISBN metadata. It is only trusted when the
        # client's own link names the ISBN (shops name artwork `_978….jpg`).
        named = {text for text in isbns_named_in(row.get("link") or "")}
        if wanted & named:
            return "isbn-exact", f"link filename states ISBN {sorted(wanted & named)[0]}"
        host = row.get("link_host") or ""
        if host == "dlhcpuzfgwwcvqgahprm.supabase.co":
            return "none", (
                "WEB LINK is a copy of our own stored cover — it cannot prove which "
                "book the artwork belongs to"
            )
        return "none", "the image URL carries no ISBN, so the book cannot be verified from it"

    if page is None:
        return "none", "no product page"
    declared = isbn_variants(*page["isbns"])
    printed = isbn_variants(*page["page_isbns"])
    if wanted & declared:
        return "isbn-exact", f"product page declares ISBN {sorted(wanted & declared)[0]}"
    if wanted & printed:
        return "isbn-page", f"ISBN {sorted(wanted & printed)[0]} printed on the product page"
    if declared or printed:
        other = sorted(declared | printed)[:3]
        return "wrong_book", f"page lists ISBN {', '.join(other)}, not {row.get('isbn')}"
    # No ISBN on the page: fall back to title agreement, which is weaker.
    best = max((title_similarity(row.get("title"), t) for t in page["titles"]), default=0.0)
    if best >= 0.85:
        return "title-product-page", f"page title agrees ({best:.0%}); no ISBN published"
    if "amazon" in (row.get("link_host") or ""):
        return "unverified", (
            "Amazon page states no ISBN and its title could not be matched "
            f"({best:.0%}); Amazon's own search is not part of this task"
        )
    return "unverified", f"page publishes no ISBN and its title only matches {best:.0%}"


def flag_small_link(link: str) -> str:
    """Flag a suspiciously small rendition when the link itself states its size."""
    sizes = re.findall(r"[?&](?:width|w|height|h)=(\d+)", link or "", re.I)
    if sizes and min(int(s) for s in sizes) < 150:
        return "link states a small rendition: " + ",".join(sizes)
    return ""


def reserve_key(row: dict[str, Any]) -> str:
    """Object key in the existing `book-covers` bucket (same convention as the
    cover import: `{CODE}_{ISBN}`), plus the source tag for traceability."""
    code = re.sub(r"[^A-Za-z0-9\-]+", "-", (row.get("code") or "book").upper()).strip("-")
    isbn = row.get("isbn") or (row.get("book_isbn") or "")
    suffix = "_client"
    return f"{code}_{isbn}{suffix}".replace("_client_client", "_client")


async def validate_row(client: httpx.AsyncClient, row: dict[str, Any], excluded: set[str]) -> dict:
    """Validate one Excel row's WEB LINK. Never raises; always returns a record."""
    result: dict[str, Any] = {
        "row": row["row"],
        "code": row["code"],
        "isbn": row["isbn"],
        "title": row["title"],
        "author": row["author"],
        "publisher": row["publisher"],
        "book_id": row["book_id"],
        "book_title": row["book_title"],
        "previous_cover_url": row["book_cover_url"],
        "previous_cover_source": row["book_cover_source"],
        "link": row["link"],
        "link_kind": row["link_kind"],
        "link_host": row["link_host"],
        "status": "",
        "reason": "",
        "evidence": "",
        "image_url": "",
        "image_width": None,
        "image_height": None,
        "image_bytes": None,
        "image_content_type": "",
        "image_sha1": "",
        "object_key": "",
        "page_title": "",
        "page_url": "",
    }

    # --- Group B: never touch a cover the Amazon automation applied -------
    if row["book_id"] and row["book_id"] in excluded:
        result["status"] = "excluded"
        result["reason"] = "cover applied by the Amazon cover automation"
        return result

    # --- Group C: structural reasons -------------------------------------
    if not row["link"]:
        result["status"] = "no_link"
        result["reason"] = "no WEB LINK in the sheet"
        return result
    if row["link_kind"] == "internal":
        result["status"] = "internal"
        result["reason"] = "WEB LINK points at our own storefront page, not a cover source"
        return result
    if not row["book_id"]:
        result["status"] = "not_in_prod"
        result["reason"] = row["match_note"]
        return result
    if not row["isbn"] or not row["isbn_valid"]:
        result["status"] = "bad_isbn"
        result["reason"] = "missing or invalid ISBN on the sheet line"
        return result

    small = flag_small_link(row["link"])

    # --- Direct image link -----------------------------------------------
    if row["link_kind"] in ("image", "amazon_image"):
        image = await fetch(client, row["link"])
        if not image.ok or not image.is_image:
            result["status"] = "broken_link"
            result["reason"] = f"image link answered {image.status} {image.content_type}".strip()
            return result
        named = isbns_named_in(image.final)
        if named and not (named & isbn_variants(row.get("isbn"))):
            result["status"] = "wrong_book"
            result["reason"] = (
                f"image filename states ISBN {sorted(named)[0]}, not {row.get('isbn')}"
            )
            return result
        evidence, detail = decide_identity(row, None, image_only=True)
        return _finalise_image(result, image.body, image.final, evidence, detail, small)

    # --- Product page -----------------------------------------------------
    page_res = await fetch(client, row["link"])
    if not page_res.ok:
        result["status"] = "broken_link"
        result["reason"] = (
            f"product page answered HTTP {page_res.status}"
            if page_res.status
            else f"product page could not be reached ({page_res.content_type})"
        )
        return result
    if page_res.is_image:  # a shop that redirects straight to the artwork
        evidence, detail = decide_identity(row, None, image_only=True)
        return _finalise_image(result, page_res.body, page_res.final, evidence, detail, small)

    page = parse_product_page(page_res.text)
    result["page_url"] = page_res.final
    result["page_title"] = (page["titles"] or [""])[0]
    evidence, detail = decide_identity(row, page, image_only=False)
    if evidence == "wrong_book":
        result["status"] = "wrong_book"
        result["reason"] = detail
        return result
    if evidence not in EVIDENCE_OK:
        result["status"] = "unverified"
        result["reason"] = detail
        return result

    markup_image = best_image_from_markup(page_res.text, page_res.final)
    candidates = cover_candidates(page, page_res.final, markup_image)
    if not candidates:
        result["status"] = "unverified"
        result["reason"] = "product page offers no cover image"
        result["evidence"] = evidence
        return result

    # Try each candidate in rank order; the first one that passes the project's
    # image validation is the cover. The image URL itself corroborates the book
    # when it names the ISBN (that is how shops name artwork files).
    first_failure = ""
    first_image_rejection = ""
    for image_url in candidates:
        image = await fetch(client, image_url, referer=page_res.final)
        if not image.ok or not image.is_image:
            first_failure = first_failure or (
                f"cover image answered HTTP {image.status} ({image.content_type or 'no type'})"
            )
            continue
        named = isbns_named_in(image_url)
        if named and not (named & isbn_variants(row.get("isbn"))) and evidence != "isbn-exact":
            first_failure = first_failure or (
                f"artwork filename states ISBN {sorted(named)[0]}, not {row.get('isbn')}"
            )
            continue
        image_detail = detail
        if named & isbn_variants(row.get("isbn")):
            image_detail = f"{detail}; artwork filename also states the ISBN"
        outcome = _finalise_image(result, image.body, image.final, evidence, image_detail, small)
        if outcome["status"] != "rejected_image":
            return outcome
        first_image_rejection = first_image_rejection or outcome["reason"]

    result["evidence"] = evidence
    if first_image_rejection:
        result["status"] = "rejected_image"
        result["reason"] = first_image_rejection
    elif first_failure.startswith("artwork filename"):
        result["status"] = "wrong_book"
        result["reason"] = first_failure
    else:
        result["status"] = "broken_link"
        result["reason"] = first_failure or "no usable cover image on the page"
    return result


def _finalise_image(
    result: dict[str, Any],
    data: bytes,
    url: str,
    evidence: str,
    detail: str,
    small: str,
) -> dict[str, Any]:
    """Run the project's own image validation and stamp the verdict."""
    import hashlib

    result["evidence"] = evidence
    result["image_url"] = url
    result["image_sha1"] = hashlib.sha1(data).hexdigest()
    try:
        image = validate_cover(data, url)
    except ImageRejected as exc:
        result["status"] = "rejected_image"
        result["reason"] = str(exc) + (f" ({small})" if small else "")
        return result
    result.update(
        image_width=image.width,
        image_height=image.height,
        image_bytes=image.bytes,
        image_content_type=image.content_type,
    )
    if evidence not in EVIDENCE_OK:
        result["status"] = "unverified"
        result["reason"] = detail
        return result
    result["status"] = "ready"
    result["reason"] = detail + (f" ({small})" if small else "")
    result["object_key"] = reserve_key(result)
    return result


# ---------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------

async def main(args: argparse.Namespace) -> int:
    profile = json.loads(Path(args.profile).read_text(encoding="utf-8"))
    exclusions = json.loads(Path(args.exclusions).read_text(encoding="utf-8"))
    excluded = {c["book_id"] for c in exclusions.get("confirmed", []) if c.get("book_id")}
    rows = profile["rows"]
    print(f"excel rows      : {len(rows)}")
    print(f"amazon excluded : {len(excluded)} books (from job items, verified live)")

    plan_path = Path(args.plan)
    previous: dict[int, dict[str, Any]] = {}
    if plan_path.exists():
        try:
            previous = {
                r["row"]: r for r in json.loads(plan_path.read_text(encoding="utf-8")).get("rows", [])
            }
        except ValueError:
            previous = {}

    # Only rows that could ever be written are fetched; the rest are decided
    # structurally (no link, internal page, unmatched, invalid ISBN, excluded).
    candidates = [
        r
        for r in rows
        if r["link"] and r["link_kind"] != "internal" and r["book_id"]
        and r["book_id"] not in excluded and r["isbn"] and r["isbn_valid"]
    ]
    if args.only:
        needles = {n.strip().upper() for n in args.only.split(",") if n.strip()}
        candidates = [r for r in candidates if r["code"] in needles or r["isbn"] in needles]
    if args.limit:
        candidates = candidates[: args.limit]
    todo = [
        r
        for r in candidates
        if args.resume is False or previous.get(r["row"], {}).get("status") not in ("ready",)
    ]
    print(f"links to validate: {len(candidates)} (todo {len(todo)})")

    results: dict[int, dict[str, Any]] = dict(previous)
    timeout = httpx.Timeout(30.0, connect=10.0)
    started = time.time()
    async with httpx.AsyncClient(timeout=timeout, headers=HEADERS) as client:
        for index, row in enumerate(todo, 1):
            try:
                record = await validate_row(client, row, excluded)
            except Exception as exc:  # noqa: BLE001 - one bad row must not stop the run
                record = {
                    "row": row["row"], "code": row["code"], "isbn": row["isbn"],
                    "title": row["title"], "book_id": row["book_id"],
                    "link": row["link"], "status": "error",
                    "reason": f"{type(exc).__name__}: {exc}",
                }
            results[row["row"]] = record
            print(f"  [{index}/{len(todo)}] {record['code']:8s} {record['status']:15s} {str(record.get('reason'))[:80]}", flush=True)
            if index % args.checkpoint_every == 0:
                _write(plan_path, rows, results, excluded)
                print(f"  checkpoint ({index}/{len(todo)})", flush=True)

    _write(plan_path, rows, results, excluded)
    counts = collections.Counter(r["status"] for r in results.values())
    print("\nstatus counts:", dict(counts.most_common()))
    print(f"elapsed: {time.time() - started:.0f}s   written: {plan_path}")
    return 0


def _write(
    path: Path, rows: list[dict[str, Any]], results: dict[int, dict[str, Any]], excluded: set[str]
) -> None:
    """Persist the full plan: every Excel row with its decision."""
    ordered = [results[key] for key in sorted(results)]
    summary = collections.Counter(r["status"] for r in ordered)
    payload = {
        "total_excel_rows": len(rows),
        "decided": len(ordered),
        "undecided": len(rows) - len(ordered),
        "status_counts": dict(summary.most_common()),
        "amazon_excluded_books": len(excluded),
        "rows_ready": [r["row"] for r in ordered if r["status"] == "ready"],
        "rows": ordered,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default=str(PROFILE))
    parser.add_argument("--exclusions", default=str(EXCLUSIONS))
    parser.add_argument("--plan", default=str(PLAN))
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--only", default="", help="comma-separated CODEs or ISBNs")
    parser.add_argument("--resume", action="store_true", help="skip rows already marked ready")
    parser.add_argument("--checkpoint-every", type=int, default=25)
    raise SystemExit(asyncio.run(main(parser.parse_args())))




