"""Remove *empty* duplicate `KEY=` lines that would override a real value.

python-dotenv keeps the last definition, so a stray empty `GOOGLE_BOOKS_API_KEY=`
below a real key silently blanks it. This script deletes empty duplicates and
never touches or prints a value.

    python scripts/fix_env_duplicates.py          # show what would change
    python scripts/fix_env_duplicates.py --apply
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

ENV = Path(__file__).resolve().parents[1] / ".env"


def main() -> int:
    apply = "--apply" in sys.argv
    if not ENV.exists():
        print("no .env")
        return 2
    text = ENV.read_text(encoding="utf-8-sig", errors="replace")
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(newline)
    counts = Counter(
        l.split("=", 1)[0].strip()
        for l in lines
        if "=" in l and not l.lstrip().startswith("#")
    )
    keep: list[str] = []
    removed: list[str] = []
    for line in lines:
        if "=" in line and not line.lstrip().startswith("#"):
            key = line.split("=", 1)[0].strip()
            value = line.split("=", 1)[1].strip()
            if counts[key] > 1 and value == "":
                removed.append(key)
                continue
        keep.append(line)
    print("removing empty duplicate line(s):", removed or "none")
    if removed and apply:
        ENV.write_text(newline.join(keep), encoding="utf-8")
        print("written")
    elif removed:
        print("(dry run — add --apply)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
