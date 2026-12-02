"""Decide whether a source listing is the same book as a stock-sheet row.

The ISBN is the primary identifier:

* exact ISBN (13 or 10, checksum-valid) -> the listing is the same book;
* no ISBN on the listing -> title comparison only, never auto-approved;
* different ISBN -> never auto-approved, whatever the title says.

Once the ISBN matches, the remaining fields (title, author, publisher, year,
binding) are compared and any material difference is recorded as a review
reason. The caller decides what to do with those reasons (auto-update or
"Needs Manual Review") — this module only measures.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Optional

from app.services.cover_import.title_match import (
    TITLE_STOPWORDS,
    main_title_match,
    norm_text,
    title_agreement,
    title_similarity,
    title_tokens,
)
from app.services.cover_import.validate import (
    clean_isbn,
    isbn10_from_isbn13,
    isbn13_from_isbn10,
)

# Decision levels, highest priority first.
ISBN_VERIFIED = "isbn_verified"
ISBN_MISMATCH = "isbn_mismatch"
ISBN_MISSING = "isbn_missing"
TITLE_ONLY = "title_only"
NO_MATCH = "no_match"

# Imprints that serve a different market than the listing (an Indian/Pakistani
# reprint on Amazon.com, say). Their names never count as a publisher mismatch.
_REGIONAL_PUB_RE = re.compile(
    r"\b(INDIA|INDIAN|PAKISTAN|PAKISTANI|SOUTH ASIAN|ASIAN|LOCAL|REPRINT|IMPRINT|"
    r"INTERNATIONAL ED|GLOBAL ED|CENGAGE|THOMSON|WADSWORTH|CABI|CAB INTERNATIONAL|ELSEVIER)\b"
)


@dataclass
class Verdict:
    level: str
    reasons: list[str] = field(default_factory=list)
    checks: dict[str, str] = field(default_factory=dict)

    @property
    def isbn_ok(self) -> bool:
        return self.level == ISBN_VERIFIED

    @property
    def needs_review(self) -> bool:
        return bool(self.reasons)


# Product/metadata comparison; title helpers live in `title_match` and are
# re-exported here so existing imports (`from matching import norm_text`, …)
# keep working unchanged.
def extract_edition(value: Optional[str]) -> Optional[int]:
    """`4TH ED`, `4th edition`, `EDITION 4` -> 4 (never the `th` in `14th`)."""
    t = norm_text(value)
    m = re.search(r"\b(\d{1,2})(?:ST|ND|RD|TH)\s+ED(?:ITION)?\b", t)
    if m:
        return int(m.group(1))
    m = re.search(r"\bEDITION\s+(\d{1,2})\b", t)
    return int(m.group(1)) if m else None


def extract_year(value: Optional[str]) -> Optional[int]:
    m = re.search(r"(1[89]\d{2}|20\d{2})", value or "")
    return int(m.group(1)) if m else None


def canonical_binding(value: Optional[str]) -> Optional[str]:
    """`PB`, `PBT`, `Paperback` -> `paperback`; `HB`, `Hardcover` -> `hardcover`."""
    t = norm_text(value)
    if not t:
        return None
    if t.startswith("HB") or "HARD" in t:
        return "hardcover"
    if t.startswith("PB") or "PAPER" in t or "SOFT" in t:
        return "paperback"
    if "EBOOK" in t or "E BOOK" in t or "KINDLE" in t:
        return "ebook"
    return t.lower()


def binding_compatible(inventory: Optional[str], product: Optional[str]) -> bool:
    """Bookstore shorthand vs. the marketplace's label for the same product.

    The stock sheet says `HB` for "hardbound/library/board book" and `PB` for
    paper/softcover. Amazon often calls a board book "Board book" or a library
    binding "Library Binding", which still is the hard-bound product shipped
    under that ISBN — that is not a mismatch, the ISBN already settled identity.
    Only a `paperback` vs `hardcover` difference is material.
    """
    inv = canonical_binding(inventory)
    prod = canonical_binding(product)
    if not inv or not prod:
        return True
    if inv == prod:
        return True
    hard_side = {"hardcover", "board book", "library binding"}
    if inv == "hardcover" and prod in hard_side:
        return True
    if prod == "hardcover" and inv in hard_side:
        return True
    if inv.startswith("paper") and prod.startswith("paper"):
        return True
    return False


def _same_house(a: str, b: str) -> bool:
    """`CABI` / `CAB International`, `Elsevier` / `Elsevier Science` are one house."""
    if not a or not b:
        return False
    if a == b or a in b or b in a:
        return True
    # Compare the first significant word (abbreviation vs full name).
    return a.split()[-1] == b.split()[-1] and len(a.split()[-1]) >= 4


def publisher_matches(inventory: Optional[str], product: Optional[str]) -> Optional[bool]:
    a, b = norm_text(inventory), norm_text(product)
    if not a or not b:
        return None
    if _same_house(a, b):
        return True
    if _REGIONAL_PUB_RE.search(a) or _REGIONAL_PUB_RE.search(b):
        return None  # regional imprint: "differs" would be noise, not a mismatch
    if set(a.split()) & set(b.split()):
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.72


_AUTHOR_SUFFIXES = {"BODO": "BOD", "BODÓ": "BOD"}


def _fold_author(value: str) -> str:
    """Fold diacritics and the client's 4-letter author shorthand."""
    t = "".join(
        ch for ch in unicodedata.normalize("NFKD", value) if not unicodedata.combining(ch)
    )
    t = norm_text(t)
    return _AUTHOR_SUFFIXES.get(t, t)


def author_matches(inventory: Optional[str], product: Optional[str]) -> Optional[bool]:
    a, b = _fold_author(inventory or ""), _fold_author(product or "")
    if not a or not b:
        return None
    if a in b or b in a:
        return True
    a_tokens = {w for w in a.split() if len(w) > 2}
    b_tokens = {w for w in b.split() if len(w) > 2}
    if a_tokens & b_tokens:
        return True
    if not a_tokens or not b_tokens:
        return None
    # No shared word: only "differs" when the surnames really disagree.
    a_surname = max(sorted(a_tokens), key=len)
    return any(
        difflib.SequenceMatcher(None, a_surname, other).ratio() >= 0.6 for other in b_tokens
    )


def isbn_variants(*values: Optional[str]) -> set[str]:
    """Every form a valid ISBN can take (digits only, ISBN-10 and ISBN-13)."""
    out: set[str] = set()
    for raw in values:
        isbn = clean_isbn(raw)
        if not isbn:
            continue
        out.add(isbn)
        if len(isbn) == 13:
            ten = isbn10_from_isbn13(isbn)
            if ten:
                out.add(ten)
        elif len(isbn) == 10:
            thirteen = isbn13_from_isbn10(isbn)
            if thirteen:
                out.add(thirteen)
    return out


@dataclass
class InventoryBook:
    title: str = ""
    author: str = ""
    publishers: str = ""
    year: str = ""
    binding: str = ""
    isbn: str = ""


@dataclass
class ProductListing:
    title: str = ""
    author: str = ""
    publisher: str = ""
    year: str = ""
    binding: str = ""
    isbn13: str = ""
    isbn10: str = ""


def compare(book: InventoryBook, product: ProductListing) -> Verdict:
    """ISBN first, then the descriptive fields. Never raises."""
    wanted = isbn_variants(book.isbn)
    candidate = isbn_variants(product.isbn13, product.isbn10)

    if not candidate:
        verdict = Verdict(ISBN_MISSING, ["The source listing shows no ISBN"])
    elif not wanted:
        verdict = Verdict(ISBN_MISSING, ["The stock sheet has no usable ISBN"])
    elif wanted & candidate:
        verdict = Verdict(ISBN_VERIFIED)
    else:
        verdict = Verdict(
            ISBN_MISMATCH,
            [
                "Source listing is a different edition (ISBN "
                f"{sorted(candidate)[0]} instead of {sorted(wanted)[0]})"
            ],
        )

    # Title — an exact score, refined for a shortened main title.
    agrees, similarity, how = title_agreement(book.title, product.title)
    verdict.checks["title"] = (
        f"main title (word overlap {similarity:.0%})" if how == "main-title" else f"{similarity:.0%}"
    )
    if how == "main-title":
        verdict.checks["title_match"] = "source lists the main title only"
    if verdict.level == ISBN_VERIFIED:
        # A shortened main title is the same book; a genuinely different title is not.
        if not agrees and similarity < 0.6:
            verdict.reasons.append(
                f"Title differs a lot from the source listing (similarity {similarity:.0%})"
            )
    elif verdict.level == ISBN_MISSING and similarity >= 0.85:
        verdict.checks["title_search"] = "title matches"
        verdict.level = TITLE_ONLY
        verdict.reasons.insert(0, "ISBN could not be verified from the source listing")

    # Author
    author_ok = author_matches(book.author, product.author)
    verdict.checks["author"] = (
        "match" if author_ok else ("n/a" if author_ok is None else "differs")
    )
    if author_ok is False:
        if verdict.level == TITLE_ONLY:
            verdict.level = NO_MATCH
        verdict.reasons.append("Author on the source listing differs")

    # Publisher
    pub_ok = publisher_matches(book.publishers, product.publisher)
    verdict.checks["publisher"] = (
        "match" if pub_ok else ("n/a" if pub_ok is None else "differs")
    )
    inventory_pub = norm_text(book.publishers)
    product_pub = norm_text(product.publisher)
    regional = any(
        word in inventory_pub and word not in product_pub
        for word in ("INDIA", "PAKISTAN", "SOUTH ASIAN", "ASIAN")
    )
    if pub_ok is False:
        verdict.reasons.append(
            f"Publisher differs (stock sheet: {book.publishers or '—'}, "
            f"source: {product.publisher or '—'})"
        )
    elif regional:
        verdict.reasons.append(
            "Regional edition noted in the stock sheet; the source market may sell "
            "the international edition with a different cover"
        )

    # Year / edition
    inv_year = extract_year(book.year)
    prod_year = extract_year(product.year)
    if inv_year and prod_year:
        delta = abs(inv_year - prod_year)
        verdict.checks["year"] = f"{inv_year} vs {prod_year}"
        if delta >= 2:
            verdict.reasons.append(
                f"Year differs by {delta} (stock sheet {inv_year}, source {prod_year})"
            )
    inv_edition = extract_edition(book.title)
    prod_edition = extract_edition(product.title) or extract_edition(product.year)
    if inv_edition and prod_edition and inv_edition != prod_edition:
        verdict.checks["edition"] = f"{inv_edition} vs {prod_edition}"
        verdict.reasons.append(
            f"Edition differs (stock sheet {inv_edition}, source {prod_edition})"
        )

    # Binding — only a paperback/hardcover difference is material.
    inv_bind = canonical_binding(book.binding)
    prod_bind = canonical_binding(product.binding)
    if inv_bind and prod_bind:
        verdict.checks["binding"] = f"{inv_bind} vs {prod_bind}"
        if not binding_compatible(book.binding, product.binding):
            verdict.reasons.append(
                f"Binding differs (stock sheet {inv_bind}, source {prod_bind})"
            )
    return verdict
