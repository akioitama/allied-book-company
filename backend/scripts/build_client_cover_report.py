"""Build the markdown tables for the client cover-update report (Step 6).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.build_client_cover_report

Read-only. Reads the task's own artefacts (profile, plan, apply state,
verification, safety audit, reconciliation, Amazon exclusions) and writes
`docs/.client-cover-report-data.json` with ready-made summary numbers and
markdown tables, which `docs/client-excel-cover-update-report.md` is built from.
Every number in the report therefore comes from measured data, not from memory.
"""

from __future__ import annotations

import collections
import json
import re
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"


def load(name: str) -> dict:
    return json.loads((DOCS / name).read_text(encoding="utf-8"))


def previous_kind(url: str | None) -> str:
    url = url or ""
    if not url:
        return "no cover stored"
    if re.search(r"book-covers/[0-9a-f]{8}-[0-9a-f]{4}-", url):
        return "our storage (per-book file)"
    if "_" in url.rsplit("/", 1)[-1]:
        return "our storage (cover-import file)"
    if "google" in url:
        return "Google-hosted"
    if "openlibrary" in url or "archive.org" in url:
        return "Open Library"
    if "media-amazon" in url or "ssl-images-amazon" in url:
        return "Amazon CDN"
    return urllib.parse.urlsplit(url).netloc or "external"


def md_table(headers: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for row in rows:
        out.append("| " + " | ".join(str(c).replace("|", "/") for c in row) + " |")
    return "\n".join(out)


def main() -> int:
    profile = load(".client-excel-profile.json")
    plan = load(".client-cover-plan.json")
    apply_state = load(".client-cover-apply-state.json")
    verification = load(".client-cover-verification.json")
    safety = load(".client-cover-safety.json")
    reconciliation = load(".client-cover-reconciliation.json")
    exclusions = load(".amazon-cover-exclusions.json")

    applied = apply_state["applied"]
    before = collections.Counter(previous_kind(v.get("previous")) for v in applied.values())
    sizes = [(v.get("width") or 0, v.get("height") or 0) for v in applied.values()]
    areas = sorted(size[0] * size[1] for size in sizes)

    # ---- group C detail ---------------------------------------------------
    c_rows = [r for r in reconciliation["rows"] if r["group"] == "C"]
    c_by_reason: dict[str, list[dict]] = collections.defaultdict(list)
    for row in c_rows:
        c_by_reason[row["reason"].split(":")[0]].append(row)
    c_hosts = {
        reason: dict(collections.Counter(urllib.parse.urlsplit(r["link"]).netloc
                                        for r in rows if r.get("link")).most_common())
        for reason, rows in c_by_reason.items()
    }

    # ---- Amazon automation evidence --------------------------------------
    jobs = collections.Counter()
    for item in exclusions["confirmed"]:
        jobs[item.get("job_label") or item["job_id"][:8]] += 1
    amazon_books = {}
    for item in exclusions["confirmed"]:
        isbn = item.get("book_isbn") or item.get("isbn")
        amazon_books.setdefault(isbn, {
            "isbn": isbn,
            "title": item.get("book_title") or item.get("title"),
            "code": item.get("code"),
            "cover": item.get("new_cover_url"),
            "items": 0,
        })
        amazon_books[isbn]["items"] += 1

    data = {
        "excel": profile["summary"],
        "plan_status": plan["status_counts"],
        "applied_count": len(applied),
        "applied_rows": [
            {
                "code": v["code"], "isbn": v["isbn"], "title": v["title"],
                "width": v.get("width"), "height": v.get("height"),
                "cover_url": v.get("cover_url"), "previous": v.get("previous"),
                "previous_kind": previous_kind(v.get("previous")),
            }
            for v in sorted(applied.values(), key=lambda x: x["code"])
        ],
        "applied_previous_kind": dict(before.most_common()),
        "applied_bytes_total": sum(v.get("bytes") or 0 for v in applied.values()),
        "applied_smallest": min(sizes, key=lambda s: s[0] * s[1]) if sizes else None,
        "applied_largest": max(sizes, key=lambda s: s[0] * s[1]) if sizes else None,
        "verification": {k: verification[k] for k in ("checked", "verified", "not_verified")},
        "safety": {k: v for k, v in safety.items() if k != "details"},
        "reconciliation": {k: v for k, v in reconciliation.items() if k != "rows"},
        "group_c": {
            "total": len(c_rows),
            "by_reason": {k: len(v) for k, v in c_by_reason.items()},
            "hosts": c_hosts,
        },
        "amazon": {
            "books": len(amazon_books),
            "success_items": exclusions["success_items_total"],
            "confirmed_items": len(exclusions["confirmed"]),
            "dropped": len(exclusions["dropped"]),
            "by_job": dict(jobs.most_common()),
            "catalogue_cover_sources": exclusions["books_cover_source_counts"],
            "book_list": [amazon_books[k] for k in sorted(amazon_books)],
        },
    }
    out = DOCS / ".client-cover-report-data.json"
    out.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")

    # Appendix table for the report: one line per updated book.
    lines = [
        "| # | CODE | ISBN | Title | Cover size | Cover it replaced |",
        "|---:|---|---|---|---|---|",
    ]
    for index, row in enumerate(data["applied_rows"], 1):
        lines.append(
            f"| {index} | `{row['code']}` | {row['isbn']} | {row['title'][:70]} | "
            f"{row['width']}x{row['height']} | {row['previous_kind']} |"
        )
    (DOCS / ".client-cover-appendix.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"appendix rows: {len(data['applied_rows'])}")
    print(f"applied: {len(applied)}  verified: {verification['verified']}/{verification['checked']}")
    print(f"previous cover kinds: {dict(before.most_common())}")
    print(f"group C: {len(c_rows)}  by reason: {data['group_c']['by_reason']}")
    print(f"amazon books: {len(amazon_books)} from {len(exclusions['confirmed'])} items; jobs: {dict(jobs.most_common())}")
    print(f"written: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
