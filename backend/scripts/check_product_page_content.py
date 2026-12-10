"""Check a product URL renders real content (title, cover, related) vs an error."""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402


def check(client: httpx.Client, url: str) -> None:
    res = client.get(url, headers={"User-Agent": "AlliedBookCoAudit/1.0"})
    body = res.text

    def has(pat: str) -> bool:
        return re.search(pat, body, re.IGNORECASE) is not None

    print(f"\n{res.status_code}  {url}")
    print(f"  error page       : {has('temporary problem on our side')}")
    m = re.search(r"<h1[^>]*>(.*?)</h1>", body, re.S)
    if m:
        print(f"  h1 text          : {re.sub(r'<[^>]+>', '', m.group(1)).strip()[:80]!r}")
    else:
        print("  h1 text          : (none)")
    print(f"  cover <img>      : {has(r'_next/image|book-covers')}")
    print(f"  'Related titles' : {has('Related titles')}")
    print(f"  ISBN row         : {has('ISBN')}")
    cat_pat = r"/shop\?category="
    print(f"  category link    : {has(cat_pat)}")
    print(f"  body length      : {len(body):,}")


def main() -> int:
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        for url in sys.argv[1:]:
            check(client, url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
