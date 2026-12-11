"""Housekeep the apply state after a successful re-run (Phase 6/8).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.reconcile_excel_web_link_state

`docs/.excel-web-link-apply-state.json` keeps the *last* outcome of every book
this task touched. A book that failed once and was then applied (or found to
already carry the same cover) on a later run must not still appear as a failure:
this script drops every `failed` entry whose CODE now has an `applied` or
`same_cover` record, and reports what is genuinely still failing.

It also reconciles the plan: a row whose cover production already serves is
marked `same_cover`, so the report and the plan agree.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
STATE = DOCS / ".excel-web-link-apply-state.json"
PLAN = DOCS / ".excel-web-link-plan.json"


def main() -> int:
    state = json.loads(STATE.read_text(encoding="utf-8"))
    applied = state.setdefault("applied", {})
    same = state.setdefault("same_cover", {})
    failed = state.setdefault("failed", {})
    settled = set(applied) | set(same)

    superseded = sorted(code for code in failed if code in settled)
    for code in superseded:
        failed.pop(code)
    STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")

    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    by_code = {row["code"]: row for row in plan["rows"]}
    for code, entry in same.items():
        if code in by_code:
            by_code[code]["status"] = "same_cover"
            by_code[code]["reason"] = entry.get("reason", "")
    # A row that was written is no longer "ready": the plan must not offer it for
    # a second write.
    for code, entry in applied.items():
        if code in by_code:
            by_code[code]["status"] = "applied"
            by_code[code]["applied_cover_url"] = entry.get("cover_url")
    PLAN.write_text(json.dumps(plan, indent=1, ensure_ascii=False), encoding="utf-8")

    print(f"applied        : {len(applied)}")
    print(f"same_cover     : {len(same)}")
    print(f"superseded     : {len(superseded)} {superseded}")
    print(f"still failing  : {len(failed)} {sorted(failed)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
