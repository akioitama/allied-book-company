"""Field-level checks for one stock-sheet row: CODE, ISBN, WEB LINK, and the
source marketplace the link points at.

Everything here is pure (no I/O) so the same rules drive the CSV preview, the
job runner and the tests.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import urlsplit

# Hosts we may fetch from. Anything else in WEB LINK is flagged for review,
# never guessed at, so the job can never be pointed at internal addresses or at
# a marketplace we have no reader for.
MARKETPLACE_DOMAINS: dict[str, str] = {
    "amazon.com": "amazon.com",
    "www.amazon.com": "amazon.com",
    "smile.amazon.com": "amazon.com",
    "amazon.co.uk": "amazon.co.uk",
    "www.amazon.co.uk": "amazon.co.uk",
    "amazon.in": "amazon.in",
    "www.amazon.in": "amazon.in",
    "amazon.de": "amazon.de",
    "www.amazon.de": "amazon.de",
    "amazon.ca": "amazon.ca",
    "www.amazon.ca": "amazon.ca",
    "amazon.com.au": "amazon.com.au",
    "www.amazon.com.au": "amazon.com.au",
}

ISBN_RE = re.compile(r"^[0-9Xx]{10}$|^[0-9]{13}$")
CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,31}$")


@dataclass
class RowIssues:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def join(self) -> str:
        return "; ".join(self.errors + self.warnings)


def clean_isbn(raw: Optional[str]) -> Optional[str]:
    """Digits (and a trailing X) only. Keeps 10- and 13-character ISBNs."""
    if not raw:
        return None
    s = re.sub(r"[^0-9Xx]", "", str(raw).strip())
    return s or None


def isbn13_checksum_ok(isbn13: str) -> bool:
    """True when a 13-digit ISBN satisfies its own check digit."""
    if len(isbn13) != 13 or not isbn13.isdigit():
        return False
    total = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(isbn13[:12]))
    return (10 - total % 10) % 10 == int(isbn13[12])


def isbn10_from_isbn13(isbn13: str) -> Optional[str]:
    """Valid 978-prefix ISBN-13 -> ISBN-10. Amazon product pages are keyed by
    the ISBN-10, so this is what the /dp/ URL is built from.

    The source ISBN-13's own check digit is verified first. Without that test an
    INVALID ISBN-13 still yields a perfectly valid-looking ISBN-10, because the
    ISBN-10 check digit is computed from the first nine data digits — the very
    digit that made the ISBN-13 invalid is discarded. That produced false
    matches: `9780470659435` (invalid) and `9780470659434` (valid) both mapped
    to `0470659432`, so a wrong edition could look like an exact ISBN match.
    """
    if len(isbn13) != 13 or not isbn13.startswith("978") or not isbn13.isdigit():
        return None
    if not isbn13_checksum_ok(isbn13):
        return None
    core = isbn13[3:12]
    total = sum((10 - i) * int(d) for i, d in enumerate(core))
    check = (11 - (total % 11)) % 11
    return core + ("X" if check == 10 else str(check))


def isbn13_from_isbn10(isbn10: str) -> Optional[str]:
    """978-prefix ISBN-13 for an ISBN-10.

    The ISBN-10 only carries 9 data digits; the ISBN-13 has 12. The three
    missing digits are the registration-group/registrant split (`1444700014`
    cannot tell `9781444700018` from `9781444700015`), so a converted value must
    be the one whose ISBN-10 conversion returns the input. That value is
    recovered from `isbn10_from_isbn13`; re-deriving the check digit from 9
    digits would hand back a different, still checksum-valid, ISBN.
    """
    if len(isbn10) != 10 or not isbn10[:9].isdigit():
        return None
    prefix = "978" + isbn10[:9]
    for tail in range(1000):
        candidate = f"{prefix}{tail:03d}"
        if isbn10_from_isbn13(candidate) == isbn10.upper():
            return candidate
    return None


def isbn_checksum_ok(isbn: str) -> bool:
    if len(isbn) == 13 and isbn.isdigit():
        total = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(isbn))
        return total % 10 == 0
    if len(isbn) == 10 and isbn[:9].isdigit() and (isbn[9].isdigit() or isbn[9] in "Xx"):
        total = sum((10 - i) * (int(d) if d.isdigit() else 10) for i, d in enumerate(isbn))
        return total % 11 == 0
    return False


def clean_code(raw: Optional[str]) -> Optional[str]:
    """Uppercase stock code. Leading zeros are kept (`0001` stays `0001`)."""
    if not raw:
        return None
    s = str(raw).strip().upper()
    return s or None


def normalize_web_link(raw: Optional[str]) -> Optional[str]:
    """`www.amazon.com` -> `https://www.amazon.com`, keeps the marketplace path."""
    if not raw:
        return None
    s = str(raw).strip()
    if not s:
        return None
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", s):
        s = "https://" + s.lstrip("/")
    return s


def _unsafe_host(host: str) -> bool:
    host = (host or "").lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def source_domain(raw: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """Return (marketplace domain, error). Only documented marketplaces pass.

    Rejects every non-http(s) scheme and internal/private hosts, so a malicious
    or broken WEB LINK can never make the backend fetch an internal resource.
    """
    url = normalize_web_link(raw)
    if not url:
        return None, None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None, "WEB LINK is not a valid URL"
    if parts.scheme not in {"http", "https"}:
        return None, f"WEB LINK scheme '{parts.scheme}' is not allowed"
    host = (parts.hostname or "").lower()
    if not host:
        return None, "WEB LINK has no host"
    if _unsafe_host(host):
        return None, "WEB LINK points to an internal address and was refused"
    domain = MARKETPLACE_DOMAINS.get(host)
    if not domain:
        return None, f"WEB LINK host '{host}' is not a supported source platform"
    return domain, None


def validate_row(values: dict[str, str]) -> RowIssues:
    """Pre-flight checks for one CSV row (drives the preview and the runner)."""
    issues = RowIssues()
    code = clean_code(values.get("CODE"))
    isbn = clean_isbn(values.get("ISBN"))
    title = (values.get("TITLE") or "").strip()

    if not code:
        issues.errors.append("CODE is missing")
    elif not CODE_RE.match(code):
        issues.errors.append(f"CODE '{values.get('CODE', '')[:32]}' has invalid characters")

    if not isbn:
        issues.errors.append("ISBN is missing")
    elif not ISBN_RE.match(isbn) or not isbn_checksum_ok(isbn):
        issues.errors.append(
            f"ISBN '{values.get('ISBN', '')}' failed the ISBN-10/13 check — "
            "it will not be searched, because an ISBN typo finds the wrong book"
        )

    if not title:
        issues.errors.append("TITLE is missing")

    domain, link_error = source_domain(values.get("WEB LINK"))
    if link_error:
        issues.errors.append(link_error)
    elif not domain:
        issues.warnings.append("WEB LINK is empty — no source platform to search")

    if not (values.get("AUTHOR") or "").strip():
        issues.warnings.append("AUTHOR is empty — only the title can be compared")
    if not (values.get("PUBLISHERS") or "").strip():
        issues.warnings.append("PUBLISHERS is empty")
    if not (values.get("YEAR") or "").strip():
        issues.warnings.append("YEAR is empty")
    return issues
