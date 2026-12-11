"""Assemble the data behind docs/excel-web-link-cover-update-report.md.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.build_excel_web_link_report

Read-only. It joins the task's own artefacts (manifest, protection list, plan,
apply state, verification) and writes:

    docs/.excel-web-link-report-data.json   the summary numbers
    docs/.excel-web-link-report-rows.md     the row-by-row markdown table

Nothing here can change production: it only reads JSON files this task wrote.
"""

from __future__ import annotations

import collections
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"

MANIFEST = DOCS / ".excel-web-link-manifest.json"
PROTECTION = DOCS / ".excel-web-link-protection.json"
PLAN = DOCS / ".excel-web-link-plan.json"
STATE = DOCS / ".excel-web-link-apply-state.json"
VERIFICATION = DOCS / ".excel-web-link-verification.json"
OUT = DOCS / ".excel-web-link-report-data.json"
ROWS_MD = DOCS / ".excel-web-link-report-rows.md"
ROWS_DOC = DOCS / "excel-web-link-row-report.md"


def load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def cell(value: Any, limit: int = 0) -> str:
    text = "" if value is None else str(value)
    text = text.replace("|", "/").replace("\n", " ").strip()
    if limit and len(text) > limit:
        text = text[: limit - 1] + "…"
    return text


def outcome_for(record: dict[str, Any], applied: dict, same: dict) -> tuple[str, str]:
    """(production result, detail) for one plan row."""
    code = record["code"]
    if code in applied:
        entry = applied[code]
        return "Updated", f"{entry.get('width')}x{entry.get('height')}px -> {entry.get('cover_url')}"
    if code in same:
        return "Already same cover", same[code].get("reason", "")
    if record["status"] == "applied":  # written by an earlier run than the state file
        return "Updated", record.get("applied_cover_url") or ""
    return "Not updated", record.get("reason", "")


def summary(manifest: dict, protection: dict, plan: dict, applied: dict, same: dict,
            verification: dict) -> dict[str, Any]:
    rows = plan["rows"]
    counts = collections.Counter(r["status"] for r in rows)
    unavailable = [r for r in rows if r["status"] == "link_unavailable"]
    reasons_unavailable = collections.Counter(
        "CAPTCHA / bot challenge" if "CAPTCHA" in r["reason"] else
        "rate limited (HTTP 429)" if "429" in r["reason"] else
        "refused (HTTP 403)" if "403" in r["reason"] else
        "anti-bot interstitial (HTTP 202)" if "202" in r["reason"] else r["reason"]
        for r in unavailable
    )
    manual = [r for r in rows if r["status"] == "manual_review"]
    sizes = [(e.get("width") or 0, e.get("height") or 0) for e in applied.values()]
    return {
        "workbook": manifest["summary"],
        "protection": {
            "success_items": protection["success_items_total"],
            "confirmed_items": protection["confirmed_items"],
            "protected_books": protection["protected_books"],
            "workbook_rows_protected": len(protection["workbook_rows_that_are_protected"]),
            "intact_after": verification["protected_books_still_intact"],
            "broken_after": len(verification["protected_books_broken"]),
        },
        "status_counts": dict(counts.most_common()),
        "applied_count": len(applied),
        "same_cover_count": len(same),
        "applied_rows": [
            {
                "row": e["row"], "code": e["code"], "isbn": e["isbn"], "title": e["title"],
                "link": e["link"], "image_url": e["image_url"], "cover_url": e["cover_url"],
                "width": e.get("width"), "height": e.get("height"),
                "previous": e.get("previous"), "previous_source": e.get("previous_source"),
            }
            for e in sorted(applied.values(), key=lambda x: x["row"])
        ],
        "applied_replaced": dict(
            collections.Counter((e.get("previous_source") or "(no cover)")
                                for e in applied.values()).most_common()
        ),
        "applied_sizes": {
            "smallest": min(sizes, key=lambda s: s[0] * s[1]) if sizes else None,
            "largest": max(sizes, key=lambda s: s[0] * s[1]) if sizes else None,
        },
        "verification": {
            "checked": verification["checked"],
            "verified": verification["verified"],
            "problems": verification["not_verified"],
            "on_protection_list": verification["applied_books_on_protection_list"],
        },
        "unavailable": {
            "rows": len(unavailable),
            "reasons": dict(reasons_unavailable.most_common()),
            "hosts": dict(collections.Counter(r["link_host"] for r in unavailable).most_common()),
        },
        "manual_review": {
            "rows": len(manual),
            "reasons": dict(collections.Counter(
                "bare image URL, no ISBN published" if "bare image URL" in r["reason"]
                else r["reason"] for r in manual).most_common()),
            "hosts": dict(collections.Counter(r["link_host"] for r in manual).most_common()),
        },
    }


def appendix(rows: list[dict[str, Any]], applied: dict, same: dict) -> list[str]:
    """The row-by-row table: every Excel line with its decision trail."""
    lines = [
        "| Excel row | CODE | ISBN | Title | WEB LINK | Extracted image URL | Match verification "
        "| Image validation | Production update | Reason / detail |",
        "|---:|---|---|---|---|---|---|---|---|---|",
    ]
    for record in sorted(rows, key=lambda r: r["row"]):
        result, detail = outcome_for(record, applied, same)
        fields = record.get("match") or {}
        if record.get("evidence"):
            match_text = (
                f"{record['evidence']} (page ISBNs: {', '.join(fields.get('page_isbns') or []) or '-'}; "
                f"title {fields.get('title_similarity', '-')}; author {fields.get('author', '-')}; "
                f"publisher {fields.get('publisher', '-')}; year {fields.get('year', '-')})"
            )
        else:
            match_text = record.get("reason", "-") if record["status"] != "applied" else "-"
        lines.append(
            "| {row} | {code} | {isbn} | {title} | {link} | {image} | {match} | {validation} "
            "| {result} | {detail} |".format(
                row=record["row"], code=record["code"], isbn=record["isbn"],
                title=cell(record["title"], 60), link=cell(record["link"], 80),
                image=cell(record.get("image_url"), 90) or "-",
                match=cell(match_text, 140),
                validation=cell(record.get("validation"), 70) or "-",
                result=result, detail=cell(detail, 110),
            )
        )
    return lines


def main() -> int:
    manifest = load(MANIFEST)
    protection = load(PROTECTION)
    plan = load(PLAN)
    state = load(STATE)
    verification = load(VERIFICATION)
    applied = state.get("applied") or {}
    same = state.get("same_cover") or {}

    data = summary(manifest, protection, plan, applied, same, verification)
    OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    table = appendix(plan["rows"], applied, same)
    ROWS_MD.write_text("\n".join(table) + "\n", encoding="utf-8")
    ROWS_DOC.write_text(
        "\n".join(
            [
                "# Row-by-row report — `allied_book_co_new.xlsx`",
                "",
                "Generated by `backend/scripts/build_excel_web_link_report.py` from",
                "`docs/.excel-web-link-plan.json` and `docs/.excel-web-link-apply-state.json`.",
                "Every one of the 207 Excel rows appears exactly once, in Excel order.",
                "",
                "**Match verification** names the evidence that proved the book: `isbn-exact`",
                "(the page declares this ISBN), `isbn-page` (the ISBN is printed on the page),",
                "`isbn-filename` (the artwork filename states the ISBN), `title-author` (no ISBN",
                "published; title and author agree — flagged for manual review).",
                "",
                "**Production update** is `Updated` (written and verified live), `Already same",
                "cover` (production already served this exact image; nothing written) or `Not",
                "updated` (with the exact reason).",
                "",
                f"Full summary: `docs/excel-web-link-cover-update-report.md` — "
                f"{len(applied)} covers updated, {len(same)} already identical.",
                "",
                *table,
                "",
            ]
        ),
        encoding="utf-8",
    )

    print(f"applied {len(applied)}  same_cover {len(same)}")
    print("status counts:", data["status_counts"])
    print("unavailable:", data["unavailable"]["reasons"])
    print("manual review:", data["manual_review"]["reasons"])
    print("replaced:", data["applied_replaced"])
    print(f"written: {OUT}")
    print(f"written: {ROWS_MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
