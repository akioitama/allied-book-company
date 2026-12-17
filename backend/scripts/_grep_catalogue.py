"""Print catalogue rows whose author or title matches a pattern (read-only).

    cd backend
    .venv\\Scripts\\python.exe -m scripts._grep_catalogue AWAN ANJUM:HALAL
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

DUMP = Path(__file__).resolve().parents[2] / "docs" / ".catalogue-dump.tsv"


def main(patterns: list[str]) -> int:
    rows = DUMP.read_text(encoding="utf-8").splitlines()[1:]
    for pattern in patterns:
        # `AUTHOR:TITLE` restricts the regex to that column
        author_part, _, title_part = pattern.partition(":")
        rx_author = re.compile(author_part, re.I) if author_part else None
        rx_title = re.compile(title_part, re.I) if title_part else None
        hits = []
        for row in rows:
            cols = row.split("\t")
            if rx_author and not rx_author.search(cols[3]):
                continue
            if rx_title and not rx_title.search(cols[2]):
                continue
            hits.append(cols)
        print(f"\n=== {pattern}  ({len(hits)} hit(s))")
        for cols in hits:
            print(f"  {cols[0]} sku={cols[1]:8s} {cols[2][:88]:88s} | {cols[3]} | {cols[4]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
