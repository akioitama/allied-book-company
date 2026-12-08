"""Phase 3: review every matching decision (read-only).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.review_client_matches [--status low] [--limit 20]

Prints the OCR text beside the chosen book for a chosen slice of decisions, so
the rules can be judged on real data. Writes nothing.
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[2]
MATCHES = ROOT / "docs" / ".client-image-matches.json"


def main(args: argparse.Namespace) -> int:
    decisions = json.loads(MATCHES.read_text(encoding="utf-8"))["decisions"]
    rows = list(decisions.values())
    print("counts:", dict(collections.Counter((r["status"], r["confidence"]) for r in rows)))

    selected = [
        r for r in rows
        if (not args.status or r["status"] == args.status)
        and (not args.confidence or r["confidence"] == args.confidence)
    ]
    print(f"showing {min(len(selected), args.limit)} of {len(selected)}\n")
    for record in selected[: args.limit]:
        best = record.get("best") or {}
        print(f"=== {record['file'][-22:]}  [{record['status']}/{record['confidence']}]")
        print(f"    OCR : {record['ocr_text'][:150]}")
        print(f"    BOOK: {str(best.get('title'))[:80]}  ({best.get('author')})")
        print(f"    cov={best.get('title_coverage')} miss={best.get('missing_ratio')} "
              f"auth={best.get('author_hit')} edn={best.get('edition_state')} score={best.get('score')}")
        if best.get("unexplained"):
            print(f"    unexplained: {best['unexplained'][:5]}")
        if record.get("rivals"):
            print(f"    rivals     : {[str(r.get('title'))[:38] for r in record['rivals'][:3]]}")
        print(f"    reason: {record['reason'][:110]}\n")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status", default="")
    parser.add_argument("--confidence", default="")
    parser.add_argument("--limit", type=int, default=15)
    raise SystemExit(main(parser.parse_args()))
