"""Write `docs/client-image-outstanding-cover-list.md` (read-only).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.write_outstanding_cover_report

Builds the outstanding-cover report from `docs/.client-image-outstanding.json`
plus the catalogue identifications established during this investigation. No
production writes of any kind.
"""

from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
DATA = DOCS / ".client-image-outstanding.json"
OUT = DOCS / "client-image-outstanding-cover-list.md"

# Catalogue identifications established by querying production for the book each
# photo shows. "None" means the book genuinely has no catalogue record.
IDENTIFIED: dict[str, dict[str, str]] = {
    "WhatsApp Image 2026-12-08 at 8.47.15 PM (2).jpeg": {
        "actual": "QUICK REVIEW SERIES FOR BDS 2ND YEAR WITH LAST 25 YEARS' SOLVED QUESTIONS 3RD ED",
        "correct": "QUICK REVIEW SERIES FOR BDS 2ND YEAR WITH LAST 25 YEARS' SOLVED QUESTIONS 3RD ED",
        "isbn": "9788131244456", "code": "— (no CODE in metadata)",
        "evidence": "OCR reads 'BDS 2ND YEAR … LAST 25 YEARS … 3RD EDITION'; one catalogue record matches all three facts",
    },
    "WhatsApp Image 2026-12-08 at 8.47.18 PM.jpeg": {
        "actual": "QUICK REVIEW SERIES FOR BDS 4TH YEAR (VOL-2) WITH LAST 25 YEARS' SOLVED QUESTIONS",
        "correct": "QUICK REVIEW SERIES FOR BDS 4TH YEAR (VOL-2) WITH LAST 25 YEARS' SOLVED QUESTIONS",
        "isbn": "9788131248805", "code": "— (no CODE in metadata)",
        "evidence": "OCR reads 'QUICK REVIEW SERIES BDS 4TH YEAR VOLUME 2'; VOL-2 record exists, VOL-1 is 9788131248799",
    },
    "WhatsApp Image 2026-12-08 at 8.47.23 PM.jpeg": {
        "actual": "ENDODONTICS PRINCIPLES AND PRACTICE (SHENOY / KUNDABALA)",
        "correct": "not resolvable — three catalogue records share this title",
        "isbn": "9788131244487 / 9788131238899 / 9780443118852",
        "code": "F9496 / E2510 / K2142",
        "evidence": "OCR prints 'SHENOY KUNDABALA' but no edition; 3 records exist (one 5th ed, one 7th ed)",
    },
    "WhatsApp Image 2026-12-08 at 8.47.29 PM (2).jpeg": {
        "actual": "QUICK REVIEW SERIES FOR BDS 1ST YEAR WITH LAST 25 YEARS' SOLVED QUESTIONS 3RD ED",
        "correct": "QUICK REVIEW SERIES FOR BDS 1ST YEAR WITH LAST 25 YEARS' SOLVED QUESTIONS 3RD ED",
        "isbn": "9788131244432", "code": "— (no CODE in metadata)",
        "evidence": "OCR reads 'BDS 1ST YEAR … LAST 25 YEARS … 3RD EDITION'; proposed record was BDS 3RD YEAR",
    },
    "WhatsApp Image 2026-12-08 at 8.47.32 PM.jpeg": {
        "actual": "CONCISE PROSTHODONTICS 2ND ED (PRAKASH / GUPTA)",
        "correct": "CONCISE PROSTHODONTICS (COMPLIMENTARY E-BOOK…) 2ND ED",
        "isbn": "9788131248782", "code": "F4819",
        "evidence": "correct record already carries a verified client cover from photo 8.47.07 PM",
    },
    "WhatsApp Image 2026-12-08 at 8.47.59 PM.jpeg": {
        "actual": "CRYPTOGRAPHY AND NETWORK SECURITY: PRINCIPLES AND PRACTICE 8TH ED (STALLINGS)",
        "correct": "CRYPTOGRAPHY AND NETWORK SECURITY PRINCIPLES AND PRACTICE 8TH ED",
        "isbn": "9789672864158", "code": "— (no CODE in metadata)",
        "evidence": "OCR names the subject and author; the record exists and is not the proposed horticulture title",
    },
    "WhatsApp Image 2026-12-08 at 8.48.13 PM (1).jpeg": {
        "actual": "PRINCIPLES OF SIGNAL PROCESSING AND LINEAR SYSTEMS (B P LATHI, INTERNATIONAL VERSION)",
        "correct": "PRINCIPLES OF SIGNAL PROCESSING AND LINEAR SYSTEMS",
        "isbn": "9780198062288", "code": "— (no CODE in metadata)",
        "evidence": "OCR title matches a distinct catalogue record; the proposal was a different Lathi title",
    },
    "WhatsApp Image 2026-12-08 at 8.48.14 PM.jpeg": {
        "actual": "MICROWAVE ENGINEERING (V KRISHNAMURTHI)",
        "correct": "MICROWAVE ENGINEERING",
        "isbn": "9789388178723", "code": "H2870",
        "evidence": "duplicate photo; the same book already got a verified client cover from 8.48.13 PM (2)",
    },
    "WhatsApp Image 2026-12-08 at 8.47.11 PM.jpeg": {
        "actual": "QUICK REVIEW SERIES FOR BDS 4TH YEAR ORTHODONTICS (J JYOTSNA RAO)",
        "correct": "QUICK REVIEW SERIES FOR BDS 4TH YEAR ORTHODONTICS WITH LAST 20 YEARS SOLVED QUESTIONS",
        "isbn": "9788131237311", "code": "A1371",
        "evidence": "book already carries a verified client cover from photo 8.47.30 PM; no action needed",
        "action": "none — this book is already covered by another photo in the batch",
    },
    "WhatsApp Image 2026-12-08 at 8.47.32 PM.jpeg": {
        "actual": "CONCISE PROSTHODONTICS 2ND ED (PRAKASH / GUPTA)",
        "correct": "CONCISE PROSTHODONTICS (COMPLIMENTARY E-BOOK…) 2ND ED",
        "isbn": "9788131248782", "code": "F4819",
        "evidence": "correct record already carries a verified client cover from photo 8.47.07 PM",
        "action": "none — this book is already covered by another photo in the batch",
    },
    "WhatsApp Image 2026-12-08 at 8.48.14 PM.jpeg": {
        "actual": "MICROWAVE ENGINEERING (V KRISHNAMURTHI)",
        "correct": "MICROWAVE ENGINEERING",
        "isbn": "9789388178723", "code": "H2870",
        "evidence": "the same book already got a verified client cover from 8.48.13 PM (2)",
        "action": "none — duplicate photo; the book's cover is already applied",
    },
    # The matcher recorded these as "not found", but the books are in the catalogue.
    "WhatsApp Image 2026-12-08 at 8.47.47 PM (1).jpeg": {
        "actual": "PRINCIPLES OF LINEAR SYSTEMS AND SIGNALS 2ND ED INTERNATIONAL VERSION (B P LATHI)",
        "correct": "PRINCIPLES OF LINEAR SYSTEMS AND SIGNALS 2ND ED INTERNATIONAL VERSION",
        "isbn": "9780198062271", "code": "— (no CODE in metadata)",
        "evidence": "matcher said 'not found', but the record exists and its title matches the OCR word for word",
        "action": "apply to 9780198062271 — the book was present all along (matcher false negative)",
    },
    "WhatsApp Image 2026-12-08 at 8.47.57 PM (1).jpeg": {
        "actual": "FUNDAMENTALS OF DATABASE SYSTEMS 7TH ED (ELMASRI / NAVATHE)",
        "correct": "FUNDAMENTALS OF DATABASE SYSTEMS 7TH ED",
        "isbn": "9789673498413", "code": "— (no CODE in metadata)",
        "evidence": "matcher said 'not found', but the record exists; OCR prints '7TH EDITION' and 'ELMASRI'",
        "action": "apply to 9789673498413 — the book was present all along (matcher false negative)",
    },
}


# Rejected landscape photos: what the image validator said and why.
REJECT_NOTE = {
    "WhatsApp Image 2026-12-08 at 8.47.37 PM (1).jpeg": "landscape photograph, ratio 1.37 (cover rule allows 0.45–1.05)",
    "WhatsApp Image 2026-12-08 at 8.47.56 PM (1).jpeg": "landscape photograph, ratio 1.36 (cover rule allows 0.45–1.05)",
    "WhatsApp Image 2026-12-08 at 8.48.03 PM.jpeg": "landscape photograph, ratio 1.33 (cover rule allows 0.45–1.05)",
    "WhatsApp Image 2026-12-08 at 8.48.05 PM.jpeg": "landscape photograph, ratio 1.34 (cover rule allows 0.45–1.05)",
}

# What the rejected landscape photographs actually show (from their OCR text).
REJECT_ACTUAL = {
    "WhatsApp Image 2026-12-08 at 8.47.37 PM (1).jpeg":
        "BUILDING CONSTRUCTION METRIC (VOLUME-3) 5TH ED — W B McKay",
    "WhatsApp Image 2026-12-08 at 8.47.56 PM (1).jpeg":
        "OBJECT-ORIENTED PROGRAMMING IN C++ 4TH ED — Robert Lafore",
    "WhatsApp Image 2026-12-08 at 8.48.03 PM.jpeg":
        "BUILDING CONSTRUCTION METRIC (VOLUME-1) 5TH ED — W B McKay",
    "WhatsApp Image 2026-12-08 at 8.48.05 PM.jpeg":
        "BUILDING CONSTRUCTION METRIC (VOLUME-2) 4TH ED — W B McKay",
}

# Ambiguous resolutions established during this investigation.
AMBIGUOUS_NOTE = {
    "WhatsApp Image 2026-12-08 at 8.47.35 PM (1).jpeg": (
        "OCR prints '3TH EDITION'. I2903 is the 3rd edition and J6071 the 2nd — the "
        "printed edition number resolves this in favour of I2903, but the matcher "
        "treated both as equal.",
        "I2903 (9789673498239) — DISCRETE-TIME SIGNAL PROCESSING 3RD ED"),
    "WhatsApp Image 2026-12-08 at 8.47.40 PM.jpeg": (
        "OCR prints 'GLOBAL EDITION MAN MALAY'. K0190 is published by PEARSON MALAYSIA; "
        "J5696 by PEARSON EDUCATION. The printed 'MALAY' points to K0190, which the "
        "report did not propose.",
        "K0190 (9789672864417) — PEARSON MALAYSIA printing"),
    "WhatsApp Image 2026-12-08 at 8.47.48 PM (1).jpeg": (
        "OCR prints 'PART I'. Two separate records exist (PART-I and PART-II); the "
        "printed part number alone resolves it.",
        "I1843 (9789698633165) — CONCRETE STRUCTURES PART-I 4TH ED"),
    "WhatsApp Image 2026-12-08 at 8.47.48 PM.jpeg": (
        "OCR prints 'PART II'. The printed part number alone resolves it.",
        "I1842 (9789698633172) — CONCRETE STRUCTURES PART-II 4TH ED"),
    "WhatsApp Image 2026-12-08 at 8.47.57 PM.jpeg": (
        "OCR prints 'SIX THEDITION' (6th) but neither record states an edition; the "
        "distinguishing axis is Pearson Malaysia (J5332) vs Pearson Education (H2058). "
        "The printed edition must be matched against the physical book's copyright page.",
        "needs the printed edition/year to choose between J5332 and H2058"),
}


def clean(text: object, limit: int = 70) -> str:
    return " ".join(str(text or "").split()).replace("|", "/")[:limit]


def main() -> int:
    rows = json.loads(DATA.read_text(encoding="utf-8"))["rows"]
    by_outcome: dict[str, list[dict]] = collections.defaultdict(list)
    for row in rows:
        by_outcome[row["outcome"]].append(row)

    # Outstanding = everything not applied, minus photos that are redundant
    # duplicates of a book already covered.
    applied = by_outcome["applied"]
    duplicates = [
        r for r in by_outcome["other"]
    ]
    outstanding = (
        by_outcome["withheld_wrong_book"]
        + by_outcome["image_rejected"]
        + by_outcome["ambiguous"]
        + by_outcome["not_in_catalogue"]
        + [r for r in by_outcome["review_pending"]]
    )

    lines: list[str] = []
    add = lines.append
    add("# Client-supplied photographs — complete outstanding cover list")
    add("")
    add("Read-only investigation. **No production change was made**: nothing uploaded,")
    add("no database record touched, no existing cover replaced.")
    add("")
    add("Sources: `docs/client-image-cover-update-report.md`,")
    add("`docs/client-image-book-matching-report.md`, the matching/apply state files and")
    add("live catalogue queries for the book each photograph shows.")
    add("")
    add("## Reconciliation")
    add("")
    add("| Measure | Count |")
    add("|---|---:|")
    add(f"| Total original photographs | **{len(rows)}** |")
    add(f"| Applied and verified (48 earlier + 25 latest) | **{len(applied)}** |")
    add(f"| Outstanding records (this list) | **{len(outstanding)}** |")
    add(f"| Redundant duplicates of already-covered books | {len(duplicates)} |")
    add("")
    add(f"`{len(applied)}` applied + `{len(outstanding)}` outstanding + `{len(duplicates)}` duplicate "
        f"= `{len(applied) + len(outstanding) + len(duplicates)}` photographs.")
    add("")
    add("### Breakdown of the outstanding records")
    add("")
    add("| Category | Count |")
    add("|---|---:|")
    add(f"| Incorrect proposed match (photo is a different book) | {len(by_outcome['withheld_wrong_book'])} |")
    add(f"| Image-validation rejection (landscape) | {len(by_outcome['image_rejected'])} |")
    add(f"| Ambiguous match (two catalogue records fit) | {len(by_outcome['ambiguous'])} |")
    add(f"| Book not in the catalogue | {len(by_outcome['not_in_catalogue'])} |")
    add(f"| **Total** | **{len(outstanding)}** |")
    add("")
    add("## Outstanding records")
    add("")
    add("| # | Photo filename | Actual book shown in photo | Proposed catalogue book | Correct catalogue book, if identified | ISBN | Book CODE | Current cover status | Exact issue | Required action |")
    add("|---|---|---|---|---|---|---|---|---|---|")

    index = 0
    ordered = (
        by_outcome["withheld_wrong_book"]
        + by_outcome["image_rejected"]
        + by_outcome["ambiguous"]
        + by_outcome["not_in_catalogue"]
    )
    for row in ordered:
        index += 1
        name = row["file"]
        proposed = row["proposed_book"] or {}
        ident = IDENTIFIED.get(name, {})
        actual = ident.get("actual") or REJECT_ACTUAL.get(name) or clean(row["ocr"], 70)
        correct = ident.get("correct") or "—"
        isbn = ident.get("isbn") or "—"
        code = ident.get("code") or proposed.get("code") or "—"

        if row["outcome"] == "withheld_wrong_book":
            issue = clean(row.get("reason") or "", 80)
            action = "re-map the photo to the correct record, then apply it"
            if name in IDENTIFIED:
                issue = clean(IDENTIFIED[name]["evidence"], 95)
                action = IDENTIFIED[name].get("action", action)
        elif row["outcome"] == "image_rejected":
            issue = REJECT_NOTE.get(name, clean(row.get("reason") or "", 80))
            action = "re-photograph the book in portrait (long edge > width), then apply"
        elif row["outcome"] == "ambiguous":
            issue, correct = AMBIGUOUS_NOTE.get(name, (clean(row.get("reason") or "", 80), "—"))
            issue = clean(issue, 95)
            action = "confirm the printed edition/part on the physical copy, then apply to that record"
        else:
            ident_nf = IDENTIFIED.get(name)
            if ident_nf:
                issue = clean(ident_nf["evidence"], 95)
                action = ident_nf.get("action", "apply to the identified record")
                correct = ident_nf["correct"]
                isbn = ident_nf["isbn"]
                code = ident_nf.get("code", code)
            else:
                issue = "the book printed on this photograph has no catalogue record"
                action = "add the book to the catalogue first (or discard the photo)"

        status = f"{row.get('current_cover_source') or 'no source'} / {'has cover' if row.get('current_cover_url') else 'no cover'}"
        add(
            f"| {index} | `{name}` | {clean(actual, 58)} | "
            f"{clean(proposed.get('title') or '—', 46)} | {clean(correct, 52)} | {isbn} | "
            f"{code} | {status} | {issue} | {action} |"
        )
    add("")

    # --- explanatory sections ------------------------------------------
    add("## Why the four landscape photographs fail")
    add("")
    add("These are **orientation** problems, not quality problems. Each image is a sharp,")
    add("complete photograph of the book, but the phone was held sideways, so the frame is")
    add("wider than it is tall:")
    add("")
    add("| Photo | Pixels | Ratio | Verdict |")
    add("|---|---|---|---|")
    for row in by_outcome["image_rejected"]:
        g = row["geometry"]
        add(f"| `{row['file']}` | {g['width']}x{g['height']} | {g['ratio']} | "
            f"{'landscape — fails the 0.45–1.05 cover rule' if not g['cover_shaped'] else 'ok'} |")
    add("")
    add("The project's `validate_cover` requires width/height between 0.45 and 1.05 so a")
    add("cover is never published stretched or sideways. Rotating these 90° would satisfy")
    add("the rule, but that needs a human decision on the intended orientation — the")
    add("automation does not guess. **Re-photographing in portrait is the cleanest fix.**")
    add("")
    add("## What each ambiguous case needs to be resolved")
    add("")
    add("| Photo | Records in play | Evidence already visible | What is still needed |")
    add("|---|---|---|---|")
    add("| `8.47.35 PM (1)` | I2903 (3rd ed) vs J6071 (2nd ed) | OCR prints **'3TH EDITION'** | confirmation that the printed edition is the 3rd, not the 2nd |")
    add("| `8.47.40 PM` | J5696 (Pearson Education) vs K0190 (Pearson Malaysia) | OCR prints **'MAN MALAY'**, matching a Malaysia printing | the imprint line on the title page |")
    add("| `8.47.48 PM (1)` | I1843 (Part-I) vs I1842 (Part-II) | OCR prints **'PART I'** | nothing further — the part number resolves it |")
    add("| `8.47.48 PM` | I1842 (Part-II) vs I1843 (Part-I) | OCR prints **'PART II'** | nothing further — the part number resolves it |")
    add("| `8.47.57 PM` | J5332 (Pearson Malaysia) vs H2058 (Pearson Education) | OCR prints **'SIX THEDITION'**; neither record states an edition | the edition and imprint printed on the physical copy |")
    add("")
    add("Note that four of the five ambiguous pairs are **already separable from the OCR**")
    add("text; the matcher scored them too conservatively. Only `8.47.57 PM` genuinely needs")
    add("information the photograph does not show.")
    add("")

    # --- discrepancies --------------------------------------------------
    add("## Discrepancies found in the original reports")
    add("")
    add("| # | Claim in the reports | What the evidence shows |")
    add("|---|---|---|")
    add("| 1 | Update report lists **1** rejected image under \"Failed or rejected (1)\" | **4** photographs were rejected by the image validator: that one plus the three *Building Construction Metric* landscape photos counted only in the later \"Rejected by the image validator\" table |")
    add("| 2 | Update report lists **5** duplicates | **4** photographs are redundant duplicates; the fifth (8.48.14 PM) is a byte-identical copy of 8.48.13 PM (2), which the matching report counts separately as the only exact duplicate |")
    add("| 3 | Matching report lists **3** books \"not found in production\" | Only **1** truly is: `QUANTITY SURVEYING CIVIL` (no catalogue row). The other two — `PRINCIPLES OF LINEAR SYSTEMS AND SIGNALS 2ND ED` (9780198062271) and `FUNDAMENTALS OF DATABASE SYSTEMS 7TH ED` (9789673498413) — **are in the catalogue**; the matcher missed them |")
    add("| 4 | Matching report calls all 5 ambiguous pairs unresolvable | **4 of the 5** carry the distinguishing facts in their own OCR text (edition number, part number, Malaysia imprint) |")
    add("| 5 | Update report says 37 manual-review records were authorised | True, but the **9 withheld** ones are wrong-book proposals, so authorisation could not make them applicable; they are outstanding, not complete |")
    add("")
    add("Totals after correction: 98 = 73 applied + 4 duplicates + 9 wrong-book + 4 rejected")
    add("+ 5 ambiguous + 3 not-found. The 3 not-found splits into 1 genuinely absent book")
    add("plus 2 matcher false negatives, which are listed with their correct records above.")
    add("")

    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"applied {len(applied)}  duplicates {len(duplicates)}  outstanding {len(outstanding)}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


