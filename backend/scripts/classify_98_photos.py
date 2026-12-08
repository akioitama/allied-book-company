"""Classify all 98 photographs into the six reconciliation categories.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.classify_98_photos

Reads the live reconciliation + live check, applies the curated photo→book
identifications established by inspection of each photograph, and writes
`docs/.client-98-classification.json` plus the markdown report.
"""

from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
RECON = DOCS / ".client-98-reconciliation.json"
LIVE = DOCS / ".client-98-live-check.json"
OUT_JSON = DOCS / ".client-98-classification.json"
OUT_MD = DOCS / "client-image-final-98-photo-reconciliation.md"

# Photographs that are a second shot of a book already covered, with the photo
# that actually provided the cover.
DUPLICATES = {
    "WhatsApp Image 2026-12-08 at 8.47.11 PM.jpeg": "8.47.30 PM (BDS 4th Year Orthodontics)",
    "WhatsApp Image 2026-12-08 at 8.47.17 PM (1).jpeg": "8.47.29 PM (BDS 3rd Year General Medicine)",
    "WhatsApp Image 2026-12-08 at 8.47.24 PM.jpeg": "8.47.15 PM (BDS 4th Year Conservative Dentistry)",
    "WhatsApp Image 2026-12-08 at 8.47.27 PM.jpeg": "8.47.29 PM (BDS 3rd Year General Medicine)",
    "WhatsApp Image 2026-12-08 at 8.47.32 PM.jpeg": "8.47.07 PM (Concise Prosthodontics)",
    "WhatsApp Image 2026-12-08 at 8.47.46 PM.jpeg": "8.47.36 PM (The 8051 Microcontroller)",
    "WhatsApp Image 2026-12-08 at 8.48.14 PM.jpeg": "8.48.13 PM (2) (Microwave Engineering)",
}

# Photographs whose *proposed* record was the wrong book, with the record the
# photograph actually shows. `applied` = that correct record already has a
# client cover from another photograph.
WRONG_MATCH = {
    "WhatsApp Image 2026-12-08 at 8.47.15 PM (2).jpeg": {
        "shows": "Quick Review Series for BDS 2nd Year with Last 25 Years' Solved Questions, 3rd Ed",
        "correct_sku": "F3880", "correct_isbn": "9788131244456",
        "correct_title": "QUICK REVIEW SERIES FOR BDS 2ND YEAR WITH LAST 25 YEARS' SOLVED QUESTIONS 3RD ED. DENTAL MATERIALS, GENERAL PATHOLOGY, MICROBIOLOGY, PHARMACOLOGY",
        "current_source": "Amazon listing",
    },
    "WhatsApp Image 2026-12-08 at 8.47.18 PM.jpeg": {
        "shows": "Quick Review Series for BDS 4th Year (Volume 2) with Last 25 Years' Solved Questions",
        "correct_sku": "C6564", "correct_isbn": "9788131248805",
        "correct_title": "QUICK REVIEW SERIES FOR BDS 4TH YEAR (VOL-2) WITH LAST 25 YEARS' SOLVED QUESTIONS (COMPLIMENTARY E-BOOK WITH DIGITAL RESOURCES) 2ND ED",
        "current_source": "Amazon listing",
    },
    "WhatsApp Image 2026-12-08 at 8.47.29 PM (2).jpeg": {
        "shows": "Quick Review Series for BDS 1st Year with Last 25 Years' Solved Questions, 3rd Ed",
        "correct_sku": "F3882", "correct_isbn": "9788131244432",
        "correct_title": "QUICK REVIEW SERIES FOR BDS 1ST YEAR WITH LAST 25 YEARS' SOLVED QUESTIONS 3RD ED",
        "current_source": "Amazon listing",
    },
    "WhatsApp Image 2026-12-08 at 8.47.59 PM.jpeg": {
        "shows": "Cryptography and Network Security: Principles and Practice, 8th Ed (Stallings)",
        "correct_sku": "J5331", "correct_isbn": "9789672864158",
        "correct_title": "CRYPTOGRAPHY AND NETWORK SECURITY PRINCIPLES AND PRACTICE 8THE ED.",
        "current_source": "Open Library",
    },
    "WhatsApp Image 2026-12-08 at 8.48.13 PM (1).jpeg": {
        "shows": "Principles of Signal Processing and Linear Systems (B. P. Lathi)",
        "correct_sku": "J3569", "correct_isbn": "9780198062288",
        "correct_title": "PRINCIPLES OF SIGNAL PROCESSING AND LINEAR SYSTEMS",
        "current_source": "Amazon listing",
    },
    "WhatsApp Image 2026-12-08 at 8.47.23 PM.jpeg": {
        "shows": "Endodontics: Principles and Practice (Shenoy / Kundabala)",
        "correct_sku": "F9496", "correct_isbn": "9788131244487",
        "correct_title": "ENDODONTICS PRINCIPLES AND PRACTICE (COMPLIMENTARY E-BOOK WITH DIGITAL RESOURCES)",
        "current_source": "Amazon listing",
    },
    "WhatsApp Image 2026-12-08 at 8.47.47 PM (1).jpeg": {
        "shows": "Principles of Linear Systems and Signals, 2nd Ed, International Version (Lathi)",
        "correct_sku": "E1962", "correct_isbn": "9780198062271",
        "correct_title": "PRINCIPLES OF LINEAR SYSTEMS AND SIGNALS 2ND ED INTERNATIONAL VERSION",
        "current_source": "Amazon listing",
    },
    "WhatsApp Image 2026-12-08 at 8.47.57 PM (1).jpeg": {
        "shows": "Fundamentals of Database Systems, 7th Ed (Elmasri / Navathe)",
        "correct_sku": "I2907", "correct_isbn": "9789673498413",
        "correct_title": "FUNDAMENTALS OF DATABASE SYSTEMS 7TH ED",
        "current_source": "No source recorded",
    },
    "WhatsApp Image 2026-12-08 at 8.47.34 PM (1).jpeg": {
        "shows": "Quantity Surveying (Civil) — for 2nd Year Civil & Architecture Technologies (Asif Sheikh)",
        "correct_sku": None, "correct_isbn": None,
        "correct_title": "NO CATALOGUE RECORD",
        "current_source": "n/a",
    },
}


def main() -> int:
    recon = json.loads(RECON.read_text(encoding="utf-8"))
    live = {r["book_id"]: r for r in json.loads(LIVE.read_text(encoding="utf-8"))["results"]}
    photos = recon["photos"]

    rows: list[dict] = []
    for p in photos:
        name = p["file"]
        book_id = p["applied_book_id"]
        entry = {
            "file": name,
            "ocr": p["ocr"][:220],
            "applied": bool(book_id),
            "book_id": book_id or p["target_book_id"],
        }
        if book_id:                                  # this photo was applied
            entry["category"] = 1
            entry["catalogue_title"] = (p["live"] or {}).get("title")
            entry["sku"] = (p["live"] or {}).get("sku")
            entry["isbn"] = (p["live"] or {}).get("isbn")
            entry["live_ok"] = bool((live.get(book_id) or {}).get("ok"))
        elif name in DUPLICATES:                     # second shot of a covered book
            entry["category"] = 6
            entry["duplicate_of"] = DUPLICATES[name]
            entry["catalogue_title"] = (p["live"] or {}).get("title")
            entry["sku"] = (p["live"] or {}).get("sku")
            entry["isbn"] = (p["live"] or {}).get("isbn")
            entry["live_ok"] = bool((live.get(p["target_book_id"]) or {}).get("ok"))
        elif name in WRONG_MATCH:
            wm = WRONG_MATCH[name]
            entry.update(wm)
            entry["category"] = 5 if not wm["correct_isbn"] else 3
            entry["proposed_title"] = (p["live"] or {}).get("title")
            entry["proposed_sku"] = (p["live"] or {}).get("sku")
        else:
            entry["category"] = 3
        rows.append(entry)

    counts = collections.Counter(r["category"] for r in rows)
    assert sum(counts.values()) == 98, counts

    # Unique books needing action (categories 3 and 5 only).
    action_rows = [r for r in rows if r["category"] in (3, 5)]
    action_books = {(r.get("correct_isbn") or r["file"]) for r in action_rows}

    OUT_JSON.write_text(json.dumps({
        "total_photographs": len(rows),
        "counts": dict(sorted(counts.items())),
        "action_photographs": len(action_rows),
        "action_unique_books": len(action_books),
        "rows": rows,
    }, indent=1, ensure_ascii=False), encoding="utf-8")

    print(f"photographs: {len(rows)}")
    for c in sorted(counts):
        print(f"  category {c}: {counts[c]}")
    print(f"action photos: {len(action_rows)}  unique books: {len(action_books)}")
    print(f"written: {OUT_JSON}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

