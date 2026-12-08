"""Summarise the completed cover audit into the report's exact metrics.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.cover_audit_report

Read-only. Consumes `docs/.cover-audit-state.json` (written by
`audit_all_production_covers.py`) and writes `docs/.cover-audit-raw.json` plus
`docs/.cover-audit-report-data.json`, which the markdown report is built from.

Counting rules enforced here
----------------------------
* books are counted by primary key (`id`) - never by job record or ISBN row;
* every book lands in exactly one verdict, so the verdicts sum to the total;
* Amazon-automation and client-Excel are *source categories* of the same books,
  reported alongside the total, never added to it;
* a book that could not be checked is a technical failure, never an invalid
  cover.
"""

from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
STATE = DOCS / ".cover-audit-state.json"
RAW = DOCS / ".cover-audit-raw.json"
OUT = DOCS / ".cover-audit-report-data.json"

VALID = "valid"
VALID_UNVERIFIED = "valid_unverified"
MISSING = "missing"
BROKEN = "broken"
INVALID_IMAGE = "invalid_image"
TECHNICAL = "technical_failure"


def invalid_kind(reason: str) -> str:
    text = reason or ""
    if "too small" in text:
        return "too small"
    if "not cover-shaped" in text:
        return "not cover-shaped"
    if "blank placeholder" in text:
        return "blank / flat tile"
    if "could not be decoded" in text or "not a decodable" in text:
        return "not a decodable image"
    if "Google 'no cover' placeholder" in text:
        return "Google placeholder"
    if "image gate" in text or "not a usable image" in text:
        return "fails magic-byte/size gate"
    return "other"


def main() -> int:
    books = list(json.loads(STATE.read_text(encoding="utf-8"))["books"].values())
    total = len(books)
    counts = collections.Counter(b["verdict"] for b in books)
    # One book, one line: the parts must add up to the whole.
    assert sum(counts.values()) == total, (counts, total)

    by_source = collections.Counter(b.get("source_category") for b in books)
    usable = [b for b in books if b["verdict"] in (VALID, VALID_UNVERIFIED)]
    confirmed = [b for b in books if b["verdict"] == VALID]
    unverified = [b for b in books if b["verdict"] == VALID_UNVERIFIED]
    invalid = [b for b in books if b["verdict"] == INVALID_IMAGE]
    broken = [b for b in books if b["verdict"] == BROKEN]
    technical = [b for b in books if b["verdict"] == TECHNICAL]

    usable_by_source = collections.Counter(b.get("source_category") for b in usable)
    confirmed_by_source = collections.Counter(b.get("source_category") for b in confirmed)
    invalid_kinds = collections.Counter(invalid_kind(b.get("reason")) for b in invalid)
    invalid_sources = collections.Counter(b.get("cover_source") or "(null)" for b in invalid)
    match_conf = collections.Counter(b.get("match") for b in usable)
    unverified_sources = collections.Counter(b.get("cover_source") or "(null)" for b in unverified)
    mismatches = [b for b in usable if b.get("match") == "mismatch"]

    # Per-source view of what is actually usable (not additive to the total).
    source_detail: dict[str, dict[str, int]] = {}
    for name in by_source:
        group = [b for b in books if b.get("source_category") == name]
        source_detail[name] = {
            "books": len(group),
            "usable": sum(1 for b in group if b["verdict"] in (VALID, VALID_UNVERIFIED)),
            "confirmed": sum(1 for b in group if b["verdict"] == VALID),
            "unverified": sum(1 for b in group if b["verdict"] == VALID_UNVERIFIED),
            "missing": sum(1 for b in group if b["verdict"] == MISSING),
            "broken": sum(1 for b in group if b["verdict"] == BROKEN),
            "invalid": sum(1 for b in group if b["verdict"] == INVALID_IMAGE),
            "technical": sum(1 for b in group if b["verdict"] == TECHNICAL),
        }

    payload = {
        "total_books": total,
        "unique_ids": len({b["id"] for b in books}),
        "counts": dict(counts),
        "usable_total": len(usable),
        "coverage_pct": round(100.0 * len(usable) / total, 2) if total else 0.0,
        "confirmed_total": len(confirmed),
        "confirmed_pct": round(100.0 * len(confirmed) / total, 2) if total else 0.0,
        "unverified_total": len(unverified),
        "source_category_totals": dict(by_source.most_common()),
        "usable_by_source": dict(usable_by_source.most_common()),
        "confirmed_by_source": dict(confirmed_by_source.most_common()),
        "source_detail": source_detail,
        "invalid_by_kind": dict(invalid_kinds.most_common()),
        "invalid_by_source": dict(invalid_sources.most_common()),
        "match_confidence": dict(match_conf.most_common()),
        "unverified_by_source": dict(unverified_sources.most_common()),
        "mismatch_count": len(mismatches),
        "mismatch_examples": [
            {"code": b.get("code"), "isbn": b.get("isbn"), "detail": b.get("match_detail"),
             "url": b.get("url")} for b in mismatches[:12]
        ],
        "broken_examples": [
            {"code": b.get("code"), "isbn": b.get("isbn"), "reason": b.get("reason"), "url": b.get("url")}
            for b in broken[:12]
        ],
        "technical_examples": [
            {"code": b.get("code"), "isbn": b.get("isbn"), "reason": b.get("reason"), "url": b.get("url")}
            for b in technical[:12]
        ],
        "invalid_examples": [
            {"code": b.get("code"), "title": b.get("title"), "reason": b.get("reason"),
             "url": b.get("url")} for b in invalid[:12]
        ],
    }
    RAW.write_text(json.dumps({"summary": payload, "books": books}, indent=1, ensure_ascii=False), encoding="utf-8")
    OUT.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")

    print(f"total books        : {total}")
    print(f"verdicts           : {dict(counts)}")
    print(f"usable covers      : {len(usable)} ({payload['coverage_pct']}%)")
    print(f"  confirmed match  : {len(confirmed)}")
    print(f"  unverified match : {len(unverified)}")
    print(f"missing            : {counts[MISSING]}")
    print(f"broken URLs        : {counts[BROKEN]}")
    print(f"invalid images     : {counts[INVALID_IMAGE]}  {dict(invalid_kinds)}")
    print(f"technical failures : {counts[TECHNICAL]}")
    print(f"source categories  : {dict(by_source.most_common())}")
    print(f"usable by source   : {dict(usable_by_source.most_common())}")
    print(f"mismatches         : {len(mismatches)}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

