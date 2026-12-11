"""Build the final report for the 43 manual-review covers (§5 of the approval).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.build_manual_review_report

Reads the pre-validation, apply-state, verification and live-check artefacts and
writes:
  * `docs/excel-web-link-manual-review-report.md`  (headline + full row table)
  * `docs/excel-web-link-manual-review-data.json`  (the numbers)
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
PRE = DOCS / ".excel-web-link-manual-prevalidation.json"
STATE = DOCS / ".excel-web-link-manual-apply-state.json"
VERIFY = DOCS / ".excel-web-link-manual-verification.json"
LIVE = DOCS / ".excel-web-link-manual-live.json"
OUT_MD = DOCS / "excel-web-link-manual-review-report.md"
OUT_JSON = DOCS / "excel-web-link-manual-review-data.json"


def build() -> dict[str, Any]:
    pre = json.loads(PRE.read_text(encoding="utf-8"))
    state = json.loads(STATE.read_text(encoding="utf-8"))
    verify = json.loads(VERIFY.read_text(encoding="utf-8"))
    live = json.loads(LIVE.read_text(encoding="utf-8"))

    applied = state.get("applied") or {}
    same = state.get("same_cover") or {}
    verified_by_code = {r["code"]: r for r in verify["results"]}
    live_by_code = {r["code"]: r for r in live["results"]}

    rows: list[dict[str, Any]] = []
    for rec in sorted(pre["rows"], key=lambda r: r["row"]):
        code = rec["code"]
        entry = applied.get(code) or same.get(code) or {}
        if code in applied:
            outcome = "updated"
        elif code in same:
            outcome = "already correct"
        else:
            outcome = "rejected"
        v = verified_by_code.get(code) or {}
        l = live_by_code.get(code) or {}
        rows.append(
            {
                "row": rec["row"],
                "code": code,
                "isbn": rec["isbn"],
                "title": rec["title"],
                "author": rec.get("author"),
                "publisher": rec.get("publisher"),
                "web_link": rec["link"],
                "image_url": entry.get("image_url") or rec.get("image_url") or "",
                "outcome": outcome,
                "reason": rec["reason"],
                "book_id": rec.get("book_id"),
                "previous_cover": entry.get("previous") or rec.get("previous_cover_url"),
                "previous_source": entry.get("previous_source")
                or rec.get("previous_cover_source"),
                "new_cover": entry.get("cover_url") or "",
                "size": f"{rec['image_width']}x{rec['image_height']}"
                if rec.get("image_width")
                else "",
                "db": v.get("verdict", "n/a"),
                "live": l.get("verdict", "n/a"),
                "note": rec.get("note", ""),
            }
        )

    return {
        "checked": len(rows),
        "updated": sum(1 for r in rows if r["outcome"] == "updated"),
        "already_correct": sum(1 for r in rows if r["outcome"] == "already correct"),
        "rejected": sum(1 for r in rows if r["outcome"] == "rejected"),
        "db_verified": verify["applied_verified"],
        "live_verified": live["verified"],
        "protected_checked": verify["protected_covers_checked"],
        "protected_broken": len(verify["protected_covers_broken"]),
        "rows": rows,
    }


def main() -> int:
    data = build()
    OUT_JSON.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")

    lines: list[str] = [
        "# Excel WEB LINK — the 43 manual-review books\n",
        "Second pass over the 43 rows the earlier run left as *manual review*: 42 bare\n"
        "image URLs that publish no ISBN, plus `J8717` (the one page that exposed no\n"
        "identifiable artwork). The client approved the supplied row-to-link\n"
        "association, so each image is used on that authorization, after the project's\n"
        "own image validation and the correct-record check.\n",
        "## Headline\n",
        "| Measure | Result |\n|---|---|",
        f"| Manual-review books in scope | **{data['checked']}** |",
        f"| **Updated in production** | **{data['updated']}** |",
        f"| Already serving the correct cover | **{data['already_correct']}** |",
        f"| Rejected (image invalid / unusable) | **{data['rejected']}** |",
        "| Still inaccessible (blocked link) | **0** |",
        f"| Production records verified | **{data['db_verified']} / {data['updated']}** |",
        f"| Live product pages verified | **{data['live_verified']} / {data['updated']}** |",
        f"| Amazon-automation covers protected | **{data['protected_checked']} checked, "
        f"{data['protected_broken']} broken** |",
        "",
        "## The 3 rejected books\n",
        "| CODE | ISBN | Title | Supplied WEB LINK | Why it was not used |\n"
        "|---|---|---|---|---|",
    ]
    for r in data["rows"]:
        if r["outcome"] != "rejected":
            continue
        lines.append(
            f"| `{r['code']}` | {r['isbn']} | {r['title'][:52]} | {r['web_link'][:70]} "
            f"| {r['reason']} |"
        )

    lines += [
        "",
        "## Full row-by-row detail\n",
        "| # | Row | CODE | ISBN | Title | WEB LINK | Image | Result | DB | Live |\n"
        "|---:|---:|---|---|---|---|---|---|---|---|",
    ]
    for i, r in enumerate(data["rows"], 1):
        db = "verified" if r["db"] == "verified" else "n/a" if r["db"] == "n/a" else "FAILED"
        lv = "verified" if r["live"] == "verified" else "n/a" if r["live"] == "n/a" else "FAILED"
        outcome = {
            "updated": "**updated**",
            "already correct": "already correct",
            "rejected": "rejected",
        }[r["outcome"]]
        lines.append(
            f"| {i} | {r['row']} | `{r['code']}` | {r['isbn']} | {r['title'][:60]} | "
            f"{r['web_link']} | {r['size'] or '—'} | {outcome} | {db} | {lv} |"
        )

    lines += [
        "",
        "## Method and notes\n",
        "* Every cover was uploaded to the existing `book-covers` bucket as\n"
        "  `{CODE}_{ISBN}_client`, read back and byte-compared before the database was\n"
        "  touched; only `cover_image_url`, `cover_source` (`client-excel`) and\n"
        "  `cover_checked_at` were written, through `Store.update_cover_if_unchanged`.\n"
        "* `J1899` already served exactly the supplied image (sha1 identical), so nothing\n"
        "  was uploaded or written for it.\n"
        "* `J8717`'s link serves a genuine 426x645 WebP but labels it\n"
        "  `application/octet-stream`. The bytes were inspected and accepted on their real\n"
        "  format instead of the host's wrong content type — the earlier run mistook it\n"
        "  for an HTML page, which is why it was queued for review.\n"
        "* `D4327` (Google Books `zoom=1`) is only 128x169 px, below the project's\n"
        "  150x200 minimum, and no larger rendition was supplied, so it was rejected.\n"
        "* `D764` and `H6335` are AVIF-only. The runtime Pillow (11.1.0) has no AVIF\n"
        "  decoder, and the only way to use them would be to substitute a different\n"
        "  rendition the client did not supply, so both were rejected.\n"
        "* No CAPTCHA, authentication or anti-bot control was bypassed; each link was\n"
        "  fetched at most twice, paced.\n"
        "* The product route is ISR-cached (`revalidate = 300`, 5 minutes), so a page can\n"
        "  serve the previous cover for a few minutes after a database update. All 39\n"
        "  were re-checked after that window.\n",
    ]
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(
        f"updated {data['updated']}  already correct {data['already_correct']}  "
        f"rejected {data['rejected']}"
    )
    print(
        f"db verified {data['db_verified']}  live verified {data['live_verified']}  "
        f"protected {data['protected_checked']} broken {data['protected_broken']}"
    )
    print(f"written: {OUT_MD}")
    print(f"written: {OUT_JSON}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
