"""HTTP status check for a list of product URLs (used for the page audit).

    .venv\\Scripts\\python.exe -m scripts.check_product_urls --urls a b c
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--urls", nargs="+", required=True)
    args = parser.parse_args()

    with httpx.Client(timeout=90, follow_redirects=True) as client:
        for url in args.urls:
            try:
                res = client.get(url, headers={"User-Agent": "AlliedBookCoAudit/1.0"})
                body = res.text
                flags = []
                if "temporary problem on our side" in body:
                    flags.append("ERROR_PAGE")
                if "couldn't load this page" in body:
                    flags.append("ERROR_HEADING")
                print(
                    f"{res.status_code}  len={len(body):>7}  "
                    f"url={url}  {' '.join(flags)}"
                )
            except Exception as exc:  # noqa: BLE001
                print(f"EXC  {type(exc).__name__}: {exc}  url={url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
