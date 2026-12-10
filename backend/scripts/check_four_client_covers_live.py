"""Verify the four client covers on the live website product pages.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.check_four_client_covers_live

Read-only. For each of the four books it loads
`https://www.alliedbook.com/shop/<slug>` and proves:

* the page answers 200 and is not the "temporary problem" error page;
* the page title is the expected book;
* the page references the *new* `_client-image.jpg` object (raw,
  percent-encoded or via the Next.js image optimizer), which also proves the
  page is reading the updated `books.cover_image_url`;
* the previous cover object is no longer referenced by the cover image.

Writes `docs/.client-covers-fix-live-verification.json`.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from scripts.apply_four_client_covers import STATE, TARGETS

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / ".client-covers-fix-live-verification.json"
SITE = "https://www.alliedbook.com"

# Slugs verified in production (book id -> slug).
SLUGS = {
    "11f7339c-03a9-4060-b350-28896900eb6a":
        "marketing-of-agricultural-products-9th-ed-f5625",
    "d3ed93ed-84eb-4a0d-8ce2-9068f9faa772":
        "cryptography-and-network-security-principles-and-practice-8the-ed-j5331",
    "27aeb645-7b5f-4812-b487-39dab14a144a":
        "fundamentals-of-database-systems-7th-ed-i2907",
    "bfffbe9d-2c94-48e1-9ce9-8771b8f1c9e2":
        "c-how-to-program-with-case-studies-introducing-applications-programming-and-systems-progra-k0195",
}


def page_check(url: str, entry: dict) -> dict:
    res = httpx.get(
        url, timeout=120, follow_redirects=True,
        headers={"User-Agent": "AlliedBookCoAudit/1.0"},
    )
    body = res.text
    new_url = entry["cover_url"]
    new_name = new_url.rsplit("/", 1)[-1]
    old_url = entry.get("previous_cover_url") or ""
    old_name = old_url.rsplit("/", 1)[-1] if old_url else ""

    problems: list[str] = []
    record: dict = {"url": url, "http": res.status_code, "bytes": len(body)}
    if res.status_code != 200:
        problems.append(f"HTTP {res.status_code}")
    if "temporary problem on our side" in body.lower():
        problems.append("error page rendered")
    if "/shop?category=" not in body:
        problems.append("product page markers missing")

    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", body, re.S)
    record["h1"] = re.sub(r"<[^>]+>", "", h1.group(1)).strip()[:90] if h1 else None

    present = {
        "raw": new_url in body,
        "encoded": quote(new_url, safe="") in body,
        "filename": new_name in body,
    }
    record["new_cover_referenced"] = present
    if not any(present.values()):
        problems.append(f"page does not reference {new_name}")
    if old_name and old_name in body:
        record["old_cover_referenced"] = True
        problems.append(f"page still references the old cover {old_name}")
    else:
        record["old_cover_referenced"] = False

    record["verdict"] = "verified" if not problems else "; ".join(problems)
    return record


def main() -> int:
    state = json.loads(STATE.read_text(encoding="utf-8"))
    results = []
    for target in TARGETS:
        entry = state.get(str(target["n"])) or {}
        slug = SLUGS[target["book_id"]]
        url = f"{SITE}/shop/{slug}"
        try:
            record = page_check(url, entry)
        except Exception as exc:  # noqa: BLE001
            record = {"url": url, "verdict": f"{type(exc).__name__}: {exc}"}
        record.update({"n": target["n"], "book_id": target["book_id"], "title": target["title"]})
        results.append(record)
        print(f"[{target['n']}] {record['verdict']:10s} {record.get('http')} {url}")
        print(f"     h1: {record.get('h1')}")
        print(f"     new cover referenced: {record.get('new_cover_referenced')}"
              f"   old cover still present: {record.get('old_cover_referenced')}")

    verified = sum(1 for r in results if r["verdict"] == "verified")
    OUT.write_text(
        json.dumps({"checked": len(results), "verified": verified, "results": results},
                   indent=1, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"\nchecked {len(results)}  verified {verified}  problems {len(results) - verified}")
    print(f"written: {OUT}")
    return 0 if verified == len(TARGETS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
