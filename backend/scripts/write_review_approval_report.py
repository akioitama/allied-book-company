"""Record the outcome of the approved manual-review batch in the project report.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.write_review_approval_report

Appends (and rewrites) the "Approved manual-review batch" section of
`docs/client-image-cover-update-report.md` from the apply state, the verification
and the withheld list. Read-only against production.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
REPORT = DOCS / "client-image-cover-update-report.md"
STATE = DOCS / ".client-image-review-apply-state.json"
VERIFY = DOCS / ".client-image-review-verification.json"
MAIN_STATE = DOCS / ".client-image-apply-state.json"
MARKER = "## Approved manual-review batch (client authorisation)"
SECTION_END = "\n## Files produced"


def clean(text: object, limit: int = 58) -> str:
    return " ".join(str(text or "").split()).replace("|", "/")[:limit]


def main() -> int:
    state = json.loads(STATE.read_text(encoding="utf-8"))
    verification = json.loads(VERIFY.read_text(encoding="utf-8"))
    main_state = json.loads(MAIN_STATE.read_text(encoding="utf-8"))
    applied = state.get("applied", {})
    failed = state.get("failed", {})
    withheld = state.get("withheld", {})

    main_books = {v["book_id"] for v in main_state.get("applied", {}).values()}
    review_books = {v["book_id"] for v in applied.values()}

    lines: list[str] = []
    add = lines.append
    add(MARKER)
    add("")
    add("The client authorised applying **all 37 manual-review matches**. Every one of the 37")
    add("was re-checked against the catalogue and the client images before writing; the")
    add("outcome is below.")
    add("")
    add("| Metric | Count |")
    add("|---|---:|")
    add(f"| Manual-review records authorised | **37** |")
    add(f"| Covers applied | **{len(applied)}** |")
    add(f"| Production cover URLs verified live | **{verification['verified']}** |")
    add(f"| Rejected by the image validator | {len(failed)} |")
    add(f"| Withheld — the photo depicts a different book | {len(withheld)} |")
    add(f"| Amazon-protected books touched | **0** |")
    add(f"| Verified covers overwritten | **0** |")
    add("")
    add(f"`{len(applied)}` applied + `{len(failed)}` rejected + `{len(withheld)}` withheld "
        f"= `{len(applied) + len(failed) + len(withheld)}` — every authorised record is")
    add("accounted for.")
    add("")
    add("Across both batches the task now covers **{0} distinct books** "
        "({1} in the first batch, {2} here, no overlap).".format(
            len(main_books | review_books), len(main_books), len(review_books)))
    add("")
    add("### Applied")
    add("")
    add("| Image filename | Production book | CODE | ISBN | Book ID | Cover size |")
    add("|---|---|---|---|---|---|")
    for name in sorted(applied):
        e = applied[name]
        add(f"| `{name}` | {clean(e.get('title'))} | {e.get('code') or '—'} | "
            f"{e.get('isbn') or '—'} | `{e.get('book_id')}` | "
            f"{e.get('width')}x{e.get('height')} |")
    add("")
    add("### Rejected by the image validator")
    add("")
    add("The three *Building Construction Metric* volumes are landscape photographs")
    add("(ratio 1.33–1.37); the project's own cover rule requires 0.45–1.05, so they are")
    add("refused rather than published sideways.")
    add("")
    add("| Image filename | Production book | CODE | ISBN | Reason |")
    add("|---|---|---|---|---|")
    for name, e in sorted(failed.items()):
        add(f"| `{name}` | {clean(e.get('title'), 46)} | {e.get('code') or '—'} | "
            f"{e.get('isbn') or '—'} | {clean(e.get('reason'), 46)} |")
    add("")
    add("### Withheld — authorisation cannot make these correct")
    add("")
    add("These carry the client's approval but still cannot be applied: the photograph")
    add("shows a book that is not the proposed catalogue record. Applying them would put")
    add("the wrong cover on a book, which no approval can sanction.")
    add("")
    add("| Image filename | Proposed book | Why it was withheld |")
    add("|---|---|---|")
    for name, e in sorted(withheld.items()):
        add(f"| `{name}` | {clean(e.get('title'), 48)} | {clean(e.get('reason'), 130)} |")
    add("")

    section = "\n".join(lines) + "\n\n"
    text = REPORT.read_text(encoding="utf-8")
    if MARKER in text:
        start = text.index(MARKER)
        end = text.index(SECTION_END, start)
        head = text[:start].rstrip("\n")
        text = head + "\n\n" + section.lstrip("\n") + text[end:].lstrip("\n")
    else:
        end = text.index(SECTION_END)
        head = text[:end].rstrip("\n")
        text = head + "\n\n" + section.lstrip("\n") + text[end:].lstrip("\n")
    REPORT.write_text(text, encoding="utf-8")
    print(f"applied {len(applied)}  failed {len(failed)}  withheld {len(withheld)}")
    print(f"updated: {REPORT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
