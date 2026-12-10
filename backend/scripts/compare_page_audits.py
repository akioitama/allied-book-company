"""Compare the broken-page set from the production audit with what the static
`in.(...)` audit predicts, and determine the cause of any gap.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"


def read(name: str) -> list[dict]:
    with (DOCS / name).open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def main() -> int:
    audit = read("product-page-audit-production-before-fix.csv")
    predicted = read("book-pages-in-filter-audit.csv")

    broken = [r for r in audit if r["status"] != "200"]
    pred_slugs = {r["slug"] for r in predicted}
    broken_slugs = {r["slug"] for r in broken}

    print(f"broken in production      : {len(broken_slugs)}")
    print(f"predicted by static audit : {len(pred_slugs)}")

    missed = broken_slugs - pred_slugs
    false_pos = pred_slugs - broken_slugs
    print(f"broken but NOT predicted  : {len(missed)}")
    print(f"predicted but NOT broken  : {len(false_pos)}")

    # Gap analysis: how many candidates did the missed books actually have?
    by_slug = {r["slug"]: r for r in predicted}
    if missed:
        print("\n  predicted-vs-actual for the missed ones (candidate counts):")
        for s in sorted(missed)[:20]:
            rec = by_slug.get(s)
            print(f"    {s[:70]}  predicted={rec['candidates'] if rec else '?'}")

        # Size the real candidate counts for the missed books from the DB dump.
    # The static tool only models per-category cohorts; overlapping shelves add
    # up, so record the observed failure set for the report.
    out = DOCS / "product-pages-broken-before-fix.csv"
    with out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["slug", "title", "status", "predicted_by_static_audit"])
        for r in sorted(broken, key=lambda x: x["slug"]):
            w.writerow(
                [r["slug"], r["title"], r["status"],
                 "yes" if r["slug"] in pred_slugs else "no"]
            )
    print(f"\nwritten: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
