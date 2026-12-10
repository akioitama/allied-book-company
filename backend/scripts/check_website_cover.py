"""Final website verification: does the live page render the NEW cover and never
the OLD one?

Separates the book's own record id (expected in the payload) from the old cover
IMAGE url (must be gone).
"""

from __future__ import annotations

import re

import httpx

PAGE = (
    "https://www.alliedbook.com/shop/"
    "evolution-of-town-planning-in-pakistan-with-a-specific-reference-"
    "to-punjab-province-g6612"
)
OLD_IMAGE = "/book-covers/a08452ae-dde4-4025-9103-6dbae9e5f1f9.jpg"
NEW_IMAGE = "/book-covers/G6612_9789695470213_client-image.jpg"


def main() -> int:
    res = httpx.get(
        PAGE, timeout=120, follow_redirects=True,
        headers={"User-Agent": "AlliedBookCoAudit/1.0"},
    )
    body = res.text

    print(f"page HTTP                 : {res.status_code}")
    print(f"page bytes                : {len(body):,}")
    print(f"NEW cover image url count : {body.count(NEW_IMAGE)}")
    print(f"OLD cover image url count : {body.count(OLD_IMAGE)}")
    print(f"sibling G8697 cover count : {body.count('G8697_9781543449013')}")
    print(f"error-boundary text       : {'temporary problem on our side' in body}")

    m = re.search(r"<h1[^>]*>(.*?)</h1>", body, re.S)
    if m:
        text = re.sub(r"<[^>]+>", "", m.group(1)).strip()
        print(f"h1                        : {text[:70]!r}")

    ok = (
        res.status_code == 200
        and body.count(NEW_IMAGE) > 0
        and body.count(OLD_IMAGE) == 0
        and body.count("G8697_9781543449013") == 0
        and "temporary problem on our side" not in body
    )
    print("\n" + ("WEBSITE SHOWS THE NEW COVER" if ok else "WEBSITE CHECK FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
