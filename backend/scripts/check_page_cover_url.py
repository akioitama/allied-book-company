"""Confirm the live product page references a specific cover image URL.

Reports whether the page HTML contains the given URL (raw or percent-encoded,
and via the /_next/image optimizer), so a cached old cover is not mistaken for
the new one.
"""

from __future__ import annotations

import re
import sys
from urllib.parse import quote

import httpx


def main() -> int:
    url = sys.argv[1]
    needle = sys.argv[2]

    res = httpx.get(url, timeout=120, follow_redirects=True,
                    headers={"User-Agent": "AlliedBookCoAudit/1.0"})
    body = res.text
    print(f"HTTP: {res.status_code}   bytes: {len(body):,}")

    variants = {
        "raw URL": needle,
        "percent-encoded": quote(needle, safe=""),
        "filename only": needle.rsplit("/", 1)[-1],
    }
    for label, value in variants.items():
        print(f"  {label:18s}: {value in body}")

    # What cover file names does the page actually render?
    found = set(re.findall(r"[A-Za-z0-9_\-]+\.(?:jpg|jpeg|png|webp)", body))
    covers = sorted(f for f in found if "client-image" in f or f[:5].isalnum())
    print("\n  cover filenames referenced on the page:")
    for name in covers[:10]:
        print(f"    {name}")

    # The old cover must NOT be referenced any more.
    old = needle.rsplit("/", 1)[0] + "/a08452ae-dde4-4025-9103-6dbae9e5f1f9.jpg"
    print(f"\n  old cover URL still present: {old in body or 'a08452ae-dde4' in body}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
