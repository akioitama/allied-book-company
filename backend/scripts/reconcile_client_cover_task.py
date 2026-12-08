"""Reconcile every Excel record into Group A / B / C (final accounting).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.reconcile_client_cover_task

Read-only. Joins the workbook profile, the validated plan, the apply state and
the Amazon exclusion list, and writes `docs/.client-cover-reconciliation.json`
with one row per Excel line plus the group totals used by the report.
"""

from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / "docs" / ".client-excel-profile.json"
PLAN = ROOT / "docs" / ".client-cover-plan.json"
EXCLUSIONS = ROOT / "docs" / ".amazon-cover-exclusions.json"
APPLY = ROOT / "docs" / ".client-cover-apply-state.json"
OUT = ROOT / "docs" / ".client-cover-reconciliation.json"

# Codes withdrawn from Group A after validation (see apply_client_cover_links).
WITHDRAWN = {
    "J3131": "sheet ISBN matches the record's isbn13 while its isbn column holds a "
             "different number — the correct edition could not be proven",
}

GROUP_C_LABEL = {
    "no_link": "no WEB LINK",
    "internal": "WEB LINK is our own storefront page",
    "not_in_prod": "not found in production",
    "bad_isbn": "missing or invalid ISBN",
    "broken_link": "broken / blocked link",
    "wrong_book": "image or page belongs to a different book",
    "unverified": "cover could not be verified against the ISBN",
    "rejected_image": "image rejected (thumbnail / placeholder / not cover-shaped)",
}


def main() -> int:
    profile = json.loads(PROFILE.read_text(encoding="utf-8"))
    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    exclusions = json.loads(EXCLUSIONS.read_text(encoding="utf-8"))
    apply_state = json.loads(APPLY.read_text(encoding="utf-8"))

    decided = {r["row"]: r for r in plan["rows"]}
    excluded_ids = {c["book_id"] for c in exclusions.get("confirmed", [])}
    applied = apply_state.get("applied", {})
    reverted = apply_state.get("reverted", {})

    rows: list[dict] = []
    for line in profile["rows"]:
        decision = decided.get(line["row"], {})
        status = decision.get("status") or ""
        code = line["code"]
        group = ""
        reason = ""

        if decision.get("status") == "excluded" or (
            line.get("book_id") and line["book_id"] in excluded_ids
        ):
            group, reason = "B", "cover applied by the Amazon cover automation"
        elif code in applied and code not in WITHDRAWN:
            group, reason = "A", "client cover applied and verified"
        elif code in reverted:
            group, reason = "C", "cover applied then withdrawn: " + WITHDRAWN.get(code, "")
        elif status in GROUP_C_LABEL:
            group, reason = "C", f"{GROUP_C_LABEL[status]}: {decision.get('reason', '')}".strip(": ")
        elif not line.get("book_id"):
            group, reason = "C", (
                "not found in production (no book with this ISBN / CODE)"
                if line.get("link") else
                "no WEB LINK in the sheet (and no production book for this ISBN / CODE)"
            )
        elif not line.get("link"):
            group, reason = "C", GROUP_C_LABEL["no_link"]
        elif line.get("link_kind") == "internal":
            group, reason = "C", GROUP_C_LABEL["internal"]
        elif not (line.get("isbn") and line.get("isbn_valid")):
            group, reason = "C", GROUP_C_LABEL["bad_isbn"]
        elif status == "ready":
            # validated but not applied (withdrawn, or a later batch)
            group, reason = "C", WITHDRAWN.get(code, "validated but not applied")
        else:
            group, reason = "C", "not evaluated"

        rows.append(
            {
                "row": line["row"],
                "code": code,
                "isbn": line["isbn"],
                "title": line["title"],
                "author": line["author"],
                "link": line.get("link"),
                "link_kind": line.get("link_kind"),
                "group": group,
                "reason": reason,
                "book_id": line.get("book_id"),
                "status": status,
                "applied_cover_url": (applied.get(code) or {}).get("cover_url"),
            }
        )

    groups = collections.Counter(r["group"] for r in rows)
    c_reasons = collections.Counter(r["reason"].split(":")[0] for r in rows if r["group"] == "C")
    payload = {
        "total_excel_rows": len(rows),
        "group_a_applied": groups["A"],
        "group_b_amazon_excluded": groups["B"],
        "group_c_needs_review": groups["C"],
        "reconciles": groups["A"] + groups["B"] + groups["C"] == len(rows),
        "group_c_reasons": dict(c_reasons.most_common()),
        "amazon_excluded_books_total": len(excluded_ids),
        "rows": rows,
    }
    OUT.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in payload.items() if k != "rows"}, indent=2))
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
