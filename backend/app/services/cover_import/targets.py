"""Amazon marketplace resolution: which domain (if any) a row is searched on.

Before Phase 6 the runner only searched Amazon when the row carried a WEB LINK,
even though `AmazonReader.search(isbn)` was always capable of an ISBN-only
search. 110 of 113 placeholder records have no WEB LINK, so they were never
looked up on the primary source at all.

The rules encoded here:

* A WEB LINK naming a supported marketplace wins (amazon.com, amazon.co.uk, …).
* An **empty** WEB LINK, with a valid ISBN, falls back to the configured
  default marketplace (`AMAZON_DEFAULT_DOMAIN`, default amazon.com) and is
  searched by ISBN.
* A WEB LINK naming any **other** host is an error. It is never silently
  rewritten to Amazon — the operator said "this book is on that platform", and
  guessing otherwise would search a marketplace they did not ask for.
* No ISBN (or an invalid one) means no Amazon search at all.

This module does no I/O, so the decision is trivially testable.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from app.core.config import settings
from app.services.cover_import.validate import (
    clean_isbn,
    isbn_checksum_ok,
    source_domain,
)

# Why the domain was chosen — recorded on the item for auditability.
REASON_LINK = "web-link"
REASON_DEFAULT = "default-domain-isbn-search"
REASON_NO_ISBN = "no-valid-isbn"
REASON_LINK_ERROR = "web-link-unsupported"


@dataclass(frozen=True)
class AmazonTarget:
    """Where (and whether) to search Amazon for one row."""

    domain: Optional[str]
    reason: str
    error: Optional[str] = None

    @property
    def searchable(self) -> bool:
        return bool(self.domain)


def resolve_amazon_target(web_link: Optional[str], isbn: Optional[str]) -> AmazonTarget:
    """Decide the Amazon marketplace for a row.

    Returns a target whose `domain` is None when Amazon must not be searched,
    together with the reason so the job can record it.
    """
    domain, link_error = source_domain(web_link)

    # A WEB LINK that names a non-marketplace host: refuse, never reinterpret.
    if link_error:
        return AmazonTarget(None, REASON_LINK_ERROR, link_error)

    # WEB LINK present and supported: use exactly that marketplace.
    if domain:
        if not _isbn_searchable(isbn):
            return AmazonTarget(None, REASON_NO_ISBN)
        return AmazonTarget(domain, REASON_LINK)

    # Empty WEB LINK: fall back to the default marketplace, but only when the
    # feature is enabled and the ISBN is usable.
    if not getattr(settings, "amazon_isbn_search_without_link", True):
        return AmazonTarget(None, REASON_LINK_ERROR, "WEB LINK is empty and ISBN-only search is disabled")
    if not _isbn_searchable(isbn):
        return AmazonTarget(None, REASON_NO_ISBN)
    default = (getattr(settings, "amazon_default_domain", "") or "").strip().lower()
    if default not in SUPPORTED_DOMAINS:
        default = "amazon.com"
    return AmazonTarget(default, REASON_DEFAULT)


def _isbn_searchable(isbn: Optional[str]) -> bool:
    cleaned = clean_isbn(isbn)
    return bool(cleaned) and isbn_checksum_ok(cleaned)


# Supported marketplace domains (the single source of truth lives in
# `validate.MARKETPLACE_DOMAINS`, which the WEB LINK validator already uses).
from app.services.cover_import.validate import MARKETPLACE_DOMAINS  # noqa: E402

SUPPORTED_DOMAINS = set(MARKETPLACE_DOMAINS.values())
