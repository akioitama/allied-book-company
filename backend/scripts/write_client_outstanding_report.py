"""Write `docs/client-books-without-updated-covers.md` (client-facing, read-only).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.write_client_outstanding_report

Uses `docs/.client-outstanding-facts.json` (live catalogue facts) and the curated
identifications below. Writes only the markdown report; nothing in production.
"""

from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
FACTS = DOCS / ".client-outstanding-facts.json"
OUT = DOCS / "client-books-without-updated-covers.md"

SOURCE_NAME = {
    "amazon-isbn": "Amazon listing",
    "google": "Google Books",
    "openlibrary": "Open Library",
    "openlibrary-isbn": "Open Library",
    "client-excel": "Client Excel sheet",
    "client-image": "Client photograph (already applied)",
    "internet_archive": "Internet Archive",
    None: "None stored",
}

# Cover source currently held by the record each photograph *actually* belongs to.
# Read from live production while preparing this report; used where the
# automatically proposed record was the wrong book, or where two records exist.
CORRECT_RECORD_SOURCE: dict[str, str | None] = {
    "9788131244456": "amazon-isbn",      # Quick Review BDS 2nd Year
    "9788131248805": "amazon-isbn",      # Quick Review BDS 4th Year Vol-2
    "9788131244432": "amazon-isbn",      # Quick Review BDS 1st Year
    "9789672864158": "openlibrary",      # Cryptography and Network Security 8th Ed
    "9780198062288": "amazon-isbn",      # Principles of Signal Processing and Linear Systems
    "9789672864417": "openlibrary",      # Electronics Fundamentals (Pearson Malaysia)
    "9780198062271": "amazon-isbn",      # Principles of Linear Systems and Signals 2nd Ed
    "9789673498413": None,               # Fundamentals of Database Systems 7th Ed
    "9788131244487": "amazon-isbn",      # Endodontics Principles and Practice (F9496)
    "9788131238899": "client-image",      # Endodontics Principles and Practice 5th Ed (E2510)
    "9780443118852": "google",            # Endodontics Principles and Practice 7th Ed (K2142)
    # Category C — records the photograph could belong to
    "9789673498239": None,               # Discrete-Time Signal Processing 3rd Ed (url set, no source)
    "9781292471167": "amazon-isbn",      # Electronics Fundamentals (Pearson Education)
    "9789698633165": "google",           # Concrete Structures Part-I
    "9789698633172": "google",           # Concrete Structures Part-II
    "9789672864127": "openlibrary",      # Digital Design (Pearson Malaysia)
    "9781292231167": "amazon-isbn",      # Digital Design (Pearson Education)
}

# Books already covered by another photograph in the same batch.
ALREADY_COVERED = {
    "WhatsApp Image 2026-12-08 at 8.47.11 PM.jpeg": {
        "shown": "Quick Review Series for BDS 4th Year – Orthodontics",
        "edition": "4th Year volume",
        "by": "WhatsApp Image 2026-12-08 at 8.47.30 PM.jpeg",
    },
    "WhatsApp Image 2026-12-08 at 8.47.17 PM (1).jpeg": {
        "shown": "Quick Review Series for BDS 3rd Year – General Medicine, General Surgery, Oral Pathology",
        "edition": "3rd Year, 3rd Edition",
        "by": "WhatsApp Image 2026-12-08 at 8.47.29 PM (1).jpeg",
    },
    "WhatsApp Image 2026-12-08 at 8.47.24 PM.jpeg": {
        "shown": "Quick Review Series for BDS 4th Year – Conservative Dentistry and Endodontics",
        "edition": "4th Year volume",
        "by": "WhatsApp Image 2026-12-08 at 8.47.15 PM (1).jpeg",
    },
    "WhatsApp Image 2026-12-08 at 8.47.27 PM.jpeg": {
        "shown": "Quick Review Series for BDS 3rd Year – General Medicine, General Surgery, Oral Pathology",
        "edition": "3rd Year, 3rd Edition",
        "by": "WhatsApp Image 2026-12-08 at 8.47.29 PM (1).jpeg",
    },
    "WhatsApp Image 2026-12-08 at 8.47.32 PM.jpeg": {
        "shown": "Concise Prosthodontics, 2nd Edition",
        "edition": "2nd Edition",
        "by": "WhatsApp Image 2026-12-08 at 8.47.07 PM.jpeg",
    },
    "WhatsApp Image 2026-12-08 at 8.47.46 PM.jpeg": {
        "shown": "The 8051 Microcontroller and Embedded Systems Using Assembly and C, 2nd Edition",
        "edition": "2nd Edition",
        "by": "WhatsApp Image 2026-12-08 at 8.47.36 PM.jpeg",
    },
    "WhatsApp Image 2026-12-08 at 8.48.14 PM.jpeg": {
        "shown": "Microwave Engineering",
        "edition": "—",
        "by": "WhatsApp Image 2026-12-08 at 8.48.13 PM (2).jpeg",
    },
}

# Category A — photograph shows a different book from the proposed record.
CATEGORY_A = {
    "WhatsApp Image 2026-12-08 at 8.47.15 PM (2).jpeg": {
        "shown": "Quick Review Series for BDS 2nd Year with Last 25 Years' Solved Questions, 3rd Edition",
        "author": "J. Jyotsna Rao",
        "edition": "2nd Year, 3rd Edition",
        "isbn": "9788131244456",
        "catalogue": "Quick Review Series for BDS 2nd Year with Last 25 Years' Solved Questions 3rd Ed",
        "code": "—",
        "why": "The photograph shows a 2nd-year Quick Review volume, but it was proposed against a "
               "completely different title (Pathology Illustrated, 8th Edition).",
        "fix": "Re-link the photograph to the BDS 2nd Year Quick Review record (ISBN 9788131244456), "
               "then apply it.",
    },
    "WhatsApp Image 2026-12-08 at 8.47.18 PM.jpeg": {
        "shown": "Quick Review Series for BDS 4th Year (Volume 2) with Last 25 Years' Solved Questions",
        "author": "J. Jyotsna Rao",
        "edition": "4th Year, Volume 2",
        "isbn": "9788131248805",
        "catalogue": "Quick Review Series for BDS 4th Year (Vol-2) with Last 25 Years' Solved Questions",
        "code": "—",
        "why": "The photograph shows a Quick Review 4th-year Volume 2, but it was proposed against "
               "Textbook of Endodontics with CD — an unrelated title.",
        "fix": "Re-link the photograph to the 4th Year Volume 2 record (ISBN 9788131248805), then apply it.",
    },
    "WhatsApp Image 2026-12-08 at 8.47.29 PM (2).jpeg": {
        "shown": "Quick Review Series for BDS 1st Year with Last 25 Years' Solved Questions, 3rd Edition",
        "author": "J. Jyotsna Rao",
        "edition": "1st Year, 3rd Edition",
        "isbn": "9788131244432",
        "catalogue": "Quick Review Series for BDS 1st Year with Last 25 Years' Solved Questions 3rd Ed",
        "code": "—",
        "why": "The photograph clearly reads \"BDS 1st Year\", but it was proposed against the 3rd-year "
               "record. The 1st-year record still has no client cover.",
        "fix": "Re-link the photograph to the BDS 1st Year record (ISBN 9788131244432), then apply it.",
    },
    "WhatsApp Image 2026-12-08 at 8.47.59 PM.jpeg": {
        "shown": "Cryptography and Network Security: Principles and Practice, 8th Edition",
        "author": "William Stallings",
        "edition": "8th Edition",
        "isbn": "9789672864158",
        "catalogue": "Cryptography and Network Security Principles and Practice 8th Ed",
        "code": "—",
        "why": "The photograph is a cryptography textbook, but it was proposed against Principles of "
               "Horticulture, 8th Edition — a completely unrelated subject.",
        "fix": "Re-link the photograph to the Cryptography record (ISBN 9789672864158), then apply it.",
    },
    "WhatsApp Image 2026-12-08 at 8.48.13 PM (1).jpeg": {
        "shown": "Principles of Signal Processing and Linear Systems, International Version",
        "author": "B. P. Lathi",
        "edition": "International Version",
        "isbn": "9780198062288",
        "catalogue": "Principles of Signal Processing and Linear Systems",
        "code": "—",
        "why": "The photograph is a different Lathi title from the one proposed (Principles of Linear "
               "Systems and Signals). Both titles exist in the catalogue.",
        "fix": "Re-link the photograph to Principles of Signal Processing and Linear Systems "
               "(ISBN 9780198062288), then apply it.",
    },
    "WhatsApp Image 2026-12-08 at 8.47.23 PM.jpeg": {
        "shown": "Endodontics: Principles and Practice",
        "author": "Arun Shenoy, Kundabala Mala",
        "edition": "Edition not printed on the cover",
        "isbn": "Not printed on the cover",
        "status_isbns": "9788131244487 / 9788131238899 / 9780443118852",
        "catalogue": "Endodontics Principles and Practice — three separate records share this title",
        "code": "F9496 / E2510 / K2142",
        "why": "Three catalogue records carry this title (including a 5th Edition and a 7th Edition). "
               "The cover does not print an edition, so the correct record cannot be chosen. "
               "If your copy is the 5th Edition, its cover has already been updated from photograph "
               "8.47.06 PM and nothing further is needed.",
        "fix": "Confirm which edition this copy is (from the title page) and we will apply the photograph "
               "to that record.",
    },
}

# Category B — photograph rejected: sideways (landscape) framing.
CATEGORY_B = {
    "WhatsApp Image 2026-12-08 at 8.47.37 PM (1).jpeg": {
        "shown": "Building Construction Metric (Volume 3), 5th Edition",
        "author": "W. B. McKay",
        "edition": "Volume 3, 5th Edition",
        "catalogue": "Building Construction Metric (Volume-3) 5th Ed",
        "code": "D9087",
    },
    "WhatsApp Image 2026-12-08 at 8.48.03 PM.jpeg": {
        "shown": "Building Construction Metric (Volume 1), 5th Edition",
        "author": "W. B. McKay",
        "edition": "Volume 1, 5th Edition",
        "catalogue": "Building Construction Metric (Volume-1) 5th Ed",
        "code": "D1444",
    },
    "WhatsApp Image 2026-12-08 at 8.48.05 PM.jpeg": {
        "shown": "Building Construction Metric (Volume 2), 4th Edition",
        "author": "W. B. McKay",
        "edition": "Volume 2, 4th Edition",
        "catalogue": "Building Construction Metric (Volume-2) 4th Ed",
        "code": "D9086",
    },
    "WhatsApp Image 2026-12-08 at 8.47.56 PM (1).jpeg": {
        "shown": "Object-Oriented Programming in C++, 4th Edition",
        "author": "Robert Lafore",
        "edition": "4th Edition",
        "catalogue": "Object-Oriented Programming in C++ 4th Ed",
        "code": "I2901",
    },
}

# Category C — title matches but the exact edition/volume/publisher is unconfirmed.
CATEGORY_C = {
    "WhatsApp Image 2026-12-08 at 8.47.35 PM (1).jpeg": {
        "shown": "Discrete-Time Signal Processing, 3rd Edition",
        "author": "Alan V. Oppenheim, Ronald W. Schafer",
        "edition": "3rd Edition (printed on cover)",
        "catalogue": "Discrete-Time Signal Processing 3rd Ed",
        "code": "I2903",
        "isbn": "9789673498239",
        "rival": "also exists as a 2nd Edition record",
        "why": "The shop holds this title as both a 2nd Edition and a 3rd Edition, and the two are "
               "separate records. The cover says 3rd Edition, but we ask you to confirm before "
               "attaching artwork to a specific record.",
        "fix": "Confirm the copy is the 3rd Edition; we then apply it to that record.",
    },
    "WhatsApp Image 2026-12-08 at 8.47.40 PM.jpeg": {
        "shown": "Electronics Fundamentals: Circuits, Devices and Applications, 9th Edition (Global Edition)",
        "author": "Thomas L. Floyd",
        "edition": "9th Edition, Global Edition",
        "catalogue": "two records exist — Pearson Education and Pearson Malaysia printings",
        "code": "J5696 / K0190",
        "isbn": "9781292471167 / 9789672864417",
        "rival": "the cover indicates a Malaysia printing",
        "why": "This title is listed twice — once as the Pearson Education printing and once as the "
               "Pearson Malaysia printing. The cover wording suggests the Malaysia printing, but we "
               "ask you to confirm the imprint before we place the artwork.",
        "fix": "Confirm the publisher printed on the title page so we apply it to the right record.",
    },
    "WhatsApp Image 2026-12-08 at 8.47.48 PM (1).jpeg": {
        "shown": "Concrete Structures, Part I, 4th Edition",
        "author": "Zahid Ahmad Siddiqi",
        "edition": "Part I, 4th Edition",
        "catalogue": "Concrete Structures Part-I 4th Ed",
        "code": "I1843",
        "isbn": "9789698633165",
        "rival": "a separate Part II record also exists",
        "why": "The shop lists Part I and Part II as two separate books. The cover reads Part I, but we "
               "ask you to confirm the part before attaching the artwork.",
        "fix": "Confirm the part number on the cover; we then apply it to the Part I record.",
    },
    "WhatsApp Image 2026-12-08 at 8.47.48 PM.jpeg": {
        "shown": "Concrete Structures, Part II, 4th Edition",
        "author": "Zahid Ahmad Siddiqi",
        "edition": "Part II, 4th Edition",
        "catalogue": "Concrete Structures Part-II 4th Ed",
        "code": "I1842",
        "isbn": "9789698633172",
        "rival": "a separate Part I record also exists",
        "why": "The shop lists Part I and Part II as two separate books. The cover reads Part II, but we "
               "ask you to confirm the part before attaching the artwork.",
        "fix": "Confirm the part number on the cover; we then apply it to the Part II record.",
    },
    "WhatsApp Image 2026-12-08 at 8.47.57 PM.jpeg": {
        "shown": "Digital Design with an Introduction to the Verilog HDL, VHDL and SystemVerilog, 6th Edition",
        "author": "M. Morris Mano, Michael D. Ciletti",
        "edition": "6th Edition (printed on cover)",
        "catalogue": "two records exist — Pearson Education and Pearson Malaysia printings",
        "code": "J5332 / H2058",
        "isbn": "9789672864127 / 9781292231167",
        "rival": "neither catalogue record states an edition",
        "why": "This title is listed twice — Pearson Education and Pearson Malaysia printings — and "
               "neither record states which edition it is. The cover says 6th Edition, so we need you "
               "to confirm both the edition and the imprint.",
        "fix": "Confirm the edition and publisher printed on the copy; we then apply it to that record.",
    },
}

# Category D — no usable catalogue match.
CATEGORY_D = {
    "WhatsApp Image 2026-12-08 at 8.47.34 PM (1).jpeg": {
        "shown": "Quantity Surveying (Civil), for 2nd Year Civil & Architecture Technologies",
        "author": "Engr. Muhammad Asif Sheikh",
        "edition": "as printed on cover",
        "catalogue": "NO RECORD — this book is not in the catalogue",
        "code": "—",
        "kind": "genuine_missing",
        "fix": "Supply the ISBN (or back cover) and we will add the book to the catalogue, then apply "
               "the photograph.",
    },
    "WhatsApp Image 2026-12-08 at 8.47.47 PM (1).jpeg": {
        "shown": "Principles of Linear Systems and Signals, 2nd Edition, International Version",
        "author": "B. P. Lathi",
        "edition": "2nd Edition, International Version",
        "catalogue": "Principles of Linear Systems and Signals 2nd Ed International Version",
        "code": "—",
        "isbn": "9780198062271",
        "kind": "false_negative",
        "fix": "The record exists — no action needed from you. We apply the photograph to it.",
    },
    "WhatsApp Image 2026-12-08 at 8.47.57 PM (1).jpeg": {
        "shown": "Fundamentals of Database Systems, 7th Edition",
        "author": "Ramez Elmasri, Shamkant B. Navathe",
        "edition": "7th Edition",
        "catalogue": "Fundamentals of Database Systems 7th Ed",
        "code": "—",
        "isbn": "9789673498413",
        "kind": "false_negative",
        "fix": "The record exists — no action needed from you. We apply the photograph to it.",
    },
}


def source_label(fact: dict, book_key: str = "live") -> str:
    live = fact.get(book_key) or {}
    src = live.get("cover_source")
    label = SOURCE_NAME.get(src, src or "None stored")
    return f"{label}" if live.get("has_cover") else "No cover stored"


def correct_record_status(fact: dict, correct_isbn: str | None) -> str:
    """Cover status of the record the photograph *actually* belongs to.

    For a wrong-match case the proposed record's status is misleading: it may be
    covered while the book in the photograph is not.
    """
    if not correct_isbn:
        return source_label(fact)
    # Some rows list several candidate ISBNs ("a / b / c"); if they disagree the
    # cell says so rather than picking one arbitrarily.
    isbns = [part.strip() for part in correct_isbn.split("/") if part.strip()]
    labels: list[str] = []
    for isbn in isbns:
        if isbn not in CORRECT_RECORD_SOURCE:
            labels.append("No cover stored")
            continue
        known = CORRECT_RECORD_SOURCE[isbn]
        if known is None:
            labels.append("Cover present (source not recorded)")
        else:
            labels.append(SOURCE_NAME.get(known, known))
    unique = list(dict.fromkeys(labels))
    return " / ".join(unique)


def main() -> int:
    data = json.loads(FACTS.read_text(encoding="utf-8"))
    facts = {f["file"]: f for f in data["facts"]}

    # --- self-validation: every photographed book must land in exactly one bucket
    buckets = {
        "A (different book)": set(CATEGORY_A),
        "B (sideways)": set(CATEGORY_B),
        "C (edition unclear)": set(CATEGORY_C),
        "D (catalogue)": set(CATEGORY_D),
        "E (already covered)": set(ALREADY_COVERED),
    }
    seen: set[str] = set()
    for label, names in buckets.items():
        overlap = seen & names
        if overlap:
            raise SystemExit(f"photograph in two buckets ({label}): {sorted(overlap)}")
        seen |= names
    unplaced = set(facts) - seen
    if unplaced:
        raise SystemExit(f"photograph not categorised: {sorted(unplaced)}")
    unknown = seen - set(facts)
    if unknown:
        raise SystemExit(f"categorised photograph not in the facts file: {sorted(unknown)}")

    outstanding_books = sum(len(v) for k, v in buckets.items() if k != "E (already covered)")
    total_photos = 73 + len(seen)
    if total_photos != 98:
        raise SystemExit(f"reconciliation failed: 73 + {len(seen)} = {total_photos}, expected 98")

    duplicate_photos = len(ALREADY_COVERED)


    lines: list[str] = []
    add = lines.append
    add("# Cover photographs received — books still needing an update")
    add("")
    add("**Prepared for:** Allied Book Company")
    add("")
    add("**Summary:** we received **98 book-cover photographs**. **73 books now have their new")
    add("cover live on the website and verified.** This report explains, book by book, why the")
    add("covers for the remaining titles could not be applied yet, and exactly what is needed")
    add("from each side to finish them.")
    add("")
    add("Nothing in the shop has been left in a broken state: every book mentioned below is")
    add("still displaying a working cover (or will show the standard placeholder). No book")
    add("record, price, stock or description was changed.")
    add("")

    # --- how to read -------------------------------------------------
    add("## How to read this report")
    add("")
    add("Two things account for most of the outstanding items, and neither is a fault in the")
    add("photographs themselves:")
    add("")
    add("1. **A photograph showing a whole book, held sideways.** Our cover system only accepts")
    add("   upright (portrait) images, so a few sideways photographs were declined automatically.")
    add("2. **Titles that exist in the shop several times over** — different editions, volumes or")
    add("   regional printings. Where the cover does not print which one it is, we cannot safely")
    add("   choose, so we ask rather than guess.")
    add("")
    add(f"{duplicate_photos} of the 98 photographs are simply **second shots of a book whose cover "
        "we had")
    add("already installed** from another photograph. Those need no action at all.")
    add("")

    # --- reconciliation table ----------------------------------------
    covered = [f for f in facts.values() if f["file"] in ALREADY_COVERED]
    outstanding_books = (
        len(CATEGORY_A) + len(CATEGORY_B) + len(CATEGORY_C) + len(CATEGORY_D)
    )
    add("## Where the 98 photographs stand")
    add("")
    add("| | Photographs | Books |")
    add("|---|---:|---:|")
    add(f"| Received from you | **98** | |")
    add(f"| Cover applied and verified on the website | **73** | **73** |")
    add(f"| Second photograph of a book already covered | **{duplicate_photos}** | 0 (already done) |")
    add(f"| Still to resolve | **{outstanding_books}** | **{outstanding_books}** |")
    add(f"| **Total** | **{73 + duplicate_photos + outstanding_books}** | |")
    add("")
    add(f"`73 + {duplicate_photos} + {outstanding_books} = "
        f"{73 + duplicate_photos + outstanding_books}` — every photograph you sent is accounted for.")
    add("")

    def table(rows: list[tuple[str, dict]], columns: list[str], cells) -> None:
        add("| # | " + " | ".join(columns) + " |")
        add("|---:|---|" + "---|" * (len(columns) - 1))
        for index, (name, info) in enumerate(rows, 1):
            fact = facts.get(name, {})
            add(f"| {index} | " + " | ".join(cells(fact, info)) + " |")
        add("")

    # ---------------- A ------------------------------------------------
    add("## A. Photographs showing a different book from the one matched")
    add("")
    add("In these cases our automatic matching paired the photograph with the wrong title in")
    add("the catalogue. The photograph itself is fine — it simply needs linking to the correct")
    add(f"record. {len(CATEGORY_A)} books are affected.")
    add("")
    table(
        sorted(CATEGORY_A.items(), key=lambda kv: kv[0]),
        ["Book shown in the photograph", "Author", "Edition / volume", "ISBN",
         "Correct catalogue title", "Catalogue code", "Photo filename",
         "Current cover on site", "Why it was not used", "What is needed"],
        lambda fact, info: [
            info["shown"], info["author"], info["edition"], info.get("isbn", "—"),
            info["catalogue"], info["code"], f"`{fact.get('file','')}`",
            correct_record_status(fact, info.get("status_isbns") or info.get("isbn")), info["why"], info["fix"],
        ],
    )

    # ---------------- B ------------------------------------------------
    add("## B. Sideways (landscape) photographs")
    add("")
    add("These four photographs show the **whole book lying horizontally**. They are sharp and")
    add("complete — the only problem is that they are wider than they are tall. Our cover display")
    add("requires an upright image, so publishing them as-is would show the cover rotated on the")
    add("website. No book was rejected for poor quality.")
    add("")
    table(
        sorted(CATEGORY_B.items(), key=lambda kv: kv[0]),
        ["Book shown in the photograph", "Author", "Edition / volume",
         "Matching catalogue title", "Catalogue code", "Photo filename",
         "Current cover on site", "Image size", "Why it was not used", "What is needed"],
        lambda fact, info: [
            info["shown"], info["author"], info["edition"], info["catalogue"], info["code"],
            f"`{fact.get('file','')}`", source_label(fact),
            f"{fact.get('geometry',{}).get('width')} × {fact.get('geometry',{}).get('height')} px "
            f"(width ÷ height = {fact.get('geometry',{}).get('ratio')})",
            "The photograph is landscape (sideways); the system only accepts upright covers.",
            "Re-photograph the book standing upright (portrait), or confirm you are happy for us "
            "to rotate it, and we will apply it.",
        ],
    )

    # ---------------- C ------------------------------------------------
    add("## C. Titles that exist in more than one edition or printing")
    add("")
    add("For these five books the title on the photograph matches, but the shop holds **more")
    add("than one record** for it — a different edition, a different volume, or a different")
    add("regional printing. Where the cover does not tell us which one this copy is, we ask")
    add("rather than risk attaching the wrong artwork.")
    add("")
    table(
        sorted(CATEGORY_C.items(), key=lambda kv: kv[0]),
        ["Book shown in the photograph", "Author", "Edition / volume",
         "Records in the catalogue", "Catalogue code", "ISBN",
         "Photo filename", "Current cover on site", "Why it was not used", "What is needed"],
        lambda fact, info: [
            info["shown"], info["author"], info["edition"], info["catalogue"],
            info["code"], info.get("isbn", "—"), f"`{fact.get('file','')}`",
            correct_record_status(fact, info.get("isbn")),
            info["why"],
            info["fix"],
        ],
    )

    # ---------------- D ------------------------------------------------
    add("## D. Books that could not be matched to a catalogue record")
    add("")
    add("Three photographs fell outside automatic matching. **Only one of them is genuinely")
    add("missing from the catalogue**; the other two are already listed and will be fixed on our")
    add("side without needing anything from you.")
    add("")
    genuine = [(k, v) for k, v in CATEGORY_D.items() if v["kind"] == "genuine_missing"]
    false_neg = [(k, v) for k, v in CATEGORY_D.items() if v["kind"] == "false_negative"]

    add("### D1. Not in the catalogue — needs adding (1 book)")
    add("")
    table(
        sorted(genuine),
        ["Book shown in the photograph", "Author", "Edition / volume",
         "Catalogue record", "Photo filename", "Current cover on site",
         "Why it was not used", "What is needed"],
        lambda fact, info: [
            info["shown"], info["author"], info["edition"], info["catalogue"],
            f"`{fact.get('file','')}`", "No catalogue record — the book is not listed",
            "This book has no record in the shop catalogue, so there is nothing to attach the "
            "photograph to.",
            info["fix"],
        ],
    )
    add("### D2. Already in the catalogue — no action needed from you (2 books)")
    add("")
    add("These two books **are** in the catalogue; our matching simply missed them. We will")
    add("apply their photographs during the next update.")
    add("")
    table(
        sorted(false_neg),
        ["Book shown in the photograph", "Author", "Edition / volume",
         "Catalogue title", "ISBN", "Photo filename", "Current cover on site",
         "Why it was not used", "What is needed"],
        lambda fact, info: [
            info["shown"], info["author"], info["edition"], info["catalogue"],
            info.get("isbn", "—"), f"`{fact.get('file','')}`", source_label(fact),
            "Our automatic matching did not find the existing record.",
            info["fix"],
        ],
    )

    # ---------------- E ------------------------------------------------
    add(f"## E. Second photographs of books already covered ({duplicate_photos} — no action needed)")
    add("")
    add("You sent more than one photograph of some books. In each case below we used one of them")
    add("and the cover is **already live**. The extra photographs need no action — they are simply")
    add("spare shots, listed here so that every file is accounted for.")
    add("")
    add("| # | Book shown | Edition / volume | Photo not needed | Cover applied from | Status |")
    add("|---:|---|---|---|---|---|")
    for index, (name, info) in enumerate(sorted(ALREADY_COVERED.items()), 1):
        add(f"| {index} | {info['shown']} | {info['edition']} | `{name}` | "
            f"`{info['by']}` | **Cover already live** |")
    add("")

    # ---------------- summary ------------------------------------------
    add("## Summary")
    add("")
    add("| Question | Answer |")
    add("|---|---:|")
    add("| Photographs received | **98** |")
    add("| Books successfully updated and verified | **73** |")
    add(f"| Books still not updated | **{outstanding_books}** |")
    add(f"| — of these, the photograph shows a different book (A) | {len(CATEGORY_A)} |")
    add(f"| — of these, the photograph is sideways (B) | {len(CATEGORY_B)} |")
    add(f"| — of these, the edition/printing needs confirming (C) | {len(CATEGORY_C)} |")
    add(f"| — of these, catalogue record missing or not matched (D) | {len(CATEGORY_D)} |")
    add(f"| Second photographs of already-covered books (E) | {duplicate_photos} |")
    add("")
    add("### What each group needs")
    add("")
    add("| Action required | Who | Books |")
    add("|---|---|---:|")
    add(f"| Nothing — the cover is already live | — | {duplicate_photos} photographs |")
    add(f"| Re-photograph the book upright | Client | {len(CATEGORY_B)} |")
    add(f"| Confirm the edition / printing on the title page | Client | {len(CATEGORY_C)} |")
    add("| Supply the ISBN or back cover for *Quantity Surveying (Civil)* | Client | 1 |")
    add(f"| Re-link the photograph to the correct catalogue title | Us | {len(CATEGORY_A)} |")
    add("| Apply the photograph to the existing record | Us | 3 |")
    add("")
    add(f"Of the {outstanding_books} books, **{len(CATEGORY_A) + 3} need work only on our side** "
        "(re-linking a photograph to the")
    add("correct title, or applying one we previously missed). The remaining")
    add(f"**{outstanding_books - (len(CATEGORY_A) + 3)}** need one small piece of information or a "
        "replacement photograph from you.")
    add("")
    add("### Count check")
    add("")
    add("| | Count |")
    add("|---|---:|")
    add("| Updated and verified | 73 |")
    add(f"| Still not updated | {outstanding_books} |")
    add(f"| Second photographs of already-covered books | {duplicate_photos} |")
    add(f"| **Total photographs received** | **{73 + duplicate_photos + outstanding_books}** |")
    add("")
    add("Every photograph you supplied is accounted for. No book was left with a broken cover,")
    add("and no catalogue information, price or stock figure was altered.")
    add("")

    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"written: {OUT}")
    print(f"  outstanding books {outstanding_books} | already covered {len(seen) - outstanding_books}")
    print(f"  A {len(CATEGORY_A)} B {len(CATEGORY_B)} C {len(CATEGORY_C)} "
          f"D {len(CATEGORY_D)} E {len(ALREADY_COVERED)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())






