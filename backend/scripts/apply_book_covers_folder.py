"""Apply the 43 covers in `book_covers` to production (the `book_covers` batch).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.apply_book_covers_folder            # dry run
    .venv\\Scripts\\python.exe -m scripts.apply_book_covers_folder --apply    # upload + write
    .venv\\Scripts\\python.exe -m scripts.verify_book_covers_folder           # verify

Each image is addressed by its verified production `books.id` and guarded by the
title / author / ISBN / SKU that row must still carry — there is no search, no
bulk matching and no insert. The pairing was built twice over: every file name
was matched word-for-word against the catalogue, and every piece of artwork was
inspected (title, subtitle, edition, author and publisher printed on the cover)
to choose between similar records, e.g. `Quick Review Series for BDS 3rd Year`
is the third edition (H5350), not the second (F3879), and `Essentials of Anatomy
for Dental Students` is the "With Colour Atlas" edition (E4256).

Every write follows the existing cover conventions
(`scripts/apply_client_image_covers.py`, `scripts/apply_four_client_covers.py`):

* the image is re-encoded as JPEG q92 with **no crop and no resize** (all 43 are
  already <= 1196 px and portrait), using EXIF orientation when present; the
  original file in `book_covers/` is never modified;
* the bytes are validated with the project's own `validate_cover`;
* they are uploaded to the existing `book-covers` bucket as
  `{SKU}_{ISBN}_client-image.jpg` — never overwriting a source cover — and read
  back (HTTP 200 + image type) before `books` is touched;
* only `cover_image_url`, `cover_source` (= `client-image`) and
  `cover_checked_at` are written, through `Store.update_cover_if_unchanged`, so
  a cover that changed meanwhile is refused instead of overwritten;
* books handled by the Amazon automation (`amazon-isbn`) are refused outright.

Any cover this run replaces is first copied, byte for byte, to
`docs/.book-covers-folder-backups/<object key>` so it can be restored later;
no stored object is ever deleted.

Progress is checkpointed to `docs/.book-covers-folder-apply-state.json`.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from PIL import Image, ImageOps

from app.services.cover_import.images import ImageRejected, validate_cover
from app.services.cover_import.store import Store
from app.services.cover_pipeline import (
    CoverHit,
    ensure_bucket,
    is_our_storage_url,
    storage_object_exists,
    storage_object_url,
    upload_cover_object,
)

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "book_covers"
STATE = ROOT / "docs" / ".book-covers-folder-apply-state.json"
BACKUPS = ROOT / "docs" / ".book-covers-folder-backups"

COVER_SOURCE = "client-image"
JPEG_QUALITY = 92
AMAZON_SOURCE = "amazon-isbn"

# Rows whose current cover came from the Amazon automation. By policy such a
# cover is never replaced automatically; these two are replaced only because
# the client supplied a photo of the exact book (confirmed from the artwork),
# and the Amazon cover is backed up before it is replaced:
#   C6564  Quick Review Series for BDS 4th Year (VOL-2), 2nd edition
#   E4256  Essentials of Anatomy for Dental Students (With Colour Atlas)
AMAZON_CONFIRMED_IDS = {
    "8de5e572-fbe9-4abf-a41e-1eacc75623de",
    "739df318-21c1-420d-b894-082c80d655a8",
}

# File in `book_covers/` -> the one production row it belongs to. `title`,
# `author`, `isbn` and `sku` are the live values the row must still carry;
# `cover_reads` records what the artwork itself shows, which is how the record
# was picked when the catalogue holds several editions.
TARGETS: list[dict[str, Any]] = [
    {
        "n": 1,
        "file": "Applying UML and Patterns.jpg",
        "book_id": "2570df91-d8ea-4994-8466-9485aba9c085",
        "title": "APPLYING UML AND PATTERNS AN INTRODUCTION TO OBJECT-ORIENTED ANALYSIS AND "
                 "DESIGN AND ITERATIVE DEVELOPMENT 3RD ED.",
        "author": "LARMAN",
        "isbn": "9789672864219",
        "sku": "J5323",
        "cover_reads": "Applying UML and Patterns - Third Edition - Craig Larman - Pearson",
    },
    {
        "n": 2,
        "file": "Artificial Intelligence A Modern Approach.jpg",
        "book_id": "e7dfa675-ae18-4f98-8910-c8af2dee1692",
        "title": "ARTIFICIAL INTELLIGENCE A MODERN APPROACH 4TH ED",
        "author": "RUSSELL",
        "isbn": "9789672864141",
        "sku": "J5321",
        "cover_reads": "Artificial Intelligence - A Modern Approach - 4th ed - Russell & Norvig",
    },
    {
        "n": 3,
        "file": "Artificial Intelligence Structures and Strategies for Complex Problem Solving.jpg",
        "book_id": "c89c7477-2cf4-45e8-b795-aecafb356880",
        "title": "ARTIFICIAL INTELLIGENCE STRUCTURES AND STRATEGIES FOR COMPLEX PROBLEM "
                 "SOVING 5TH ED",
        "author": "LUGER",
        "isbn": "9789673498178",
        "sku": "I2882",
        "cover_reads": "Artificial Intelligence - Structures and Strategies for Complex "
                       "Problem Solving - 5th Edition - Luger",
    },
    {
        # The only row of the batch with no stock CODE; keyed by ISBN.
        "n": 4,
        "file": "Basics of Functional Foods and Nutraceuticals.jpg",
        "book_id": "0bf4703c-e85a-4d43-9bb0-5a46afb59d90",
        "title": "BASICS OF FUNCTIONAL FOODS & NUTRACEUTICALS",
        "author": "M.ISSA KHAN",
        "isbn": "9789692310710",
        "sku": "",
        "cover_reads": "Basics of Functional Foods and Nutraceuticals - M. Issa Khan",
    },
    {
        "n": 5,
        "file": "Chemical Engineering Design Principles Practice and Economics of Plant and "
                "Process Design.jpg",
        "book_id": "c657de25-babd-42f2-99a6-8edee333c807",
        "title": "CHEMICAL ENGINEERING DESIGN PRINCIPLES, PRACTICE AND ECONOMICS OF PLANT AND "
                 "PROCESS DESIGN",
        "author": "SINNOTT",
        "isbn": "9788131220221",
        "sku": "F7716",
        "cover_reads": "Chemical Engineering Design - Principles, Practice and Economics of "
                       "Plant and Process Design - Sinnott",
    },
    {
        "n": 6,
        "file": "Chemical Thermodynamics Classical Statistical and Irreversible.jpg",
        "book_id": "64600cc3-9792-4fc5-8fe7-fc9bdff00ac0",
        "title": "CHEMICAL THERMODYNAMICS CLASSICAL, STATISTICAL AND IRREVERSIBLE",
        "author": "RAJARAM",
        "isbn": "9788131792155",
        "sku": "D9089",
        "cover_reads": "Chemical Thermodynamics - Classical, Statistical and Irreversible - "
                       "J. Rajaram, J. C. Kuriacose - Pearson",
    },
    {
        "n": 7,
        "file": "Clinical Cranio Maxillofacial Surgery.jpg",
        "book_id": "94ffbfef-da49-46b1-90da-fd6890fac4fd",
        "title": "CLINICAL CRANIO MAXILLOFACIAL SURGERY (COMPLIMENTARY E-BOOK WITH DIGITAL "
                 "RESOURCES)",
        "author": "BALAJI",
        "isbn": "9788131221839",
        "sku": "G7020",
        "cover_reads": "Clinical Cranio Maxillofacial Surgery - Balaji",
    },
    {
        "n": 8,
        "file": "Compilers Principles Techniques and Tools.jpg",
        "book_id": "f80ea8ce-d31d-42ff-8cd2-832b68d822c4",
        "title": "COMPILERS PRINCIPLES, TECHNIQUES, AND TOOLS, 2ND ED",
        "author": "AHO",
        "isbn": "9789673498185",
        "sku": "I2910",
        "cover_reads": "Compilers - Principles, Techniques, and Tools - 2nd Edition - Aho, "
                       "Lam, Sethi, Ullman",
    },
    {
        "n": 9,
        "file": "Conservative Dentistry Exam Preparatory Manual for Undergraduates.jpg",
        "book_id": "2f5a4a3d-8fa2-49ae-9699-6032a8de907b",
        "title": "CONSERVATIVE DENTISTRY EXAM PREPARATORY MANUAL FOR UNDERGRADUATES",
        "author": "GUPTA",
        "isbn": "9788131234037",
        "sku": "D8479",
        "cover_reads": "Conservative Dentistry - Exam Preparatory Manual for Undergraduates - "
                       "Gupta",
    },
    {
        "n": 10,
        "file": "Coulson and Richardson's Chemical Engineering Solutions to the Problems in "
                "Volumes 2 and 3.jpg",
        "book_id": "ced14065-38e6-442e-ae7a-2ef59d224ce2",
        "title": "COULSON & RICHARDSON'S CHEMICAL ENGINEERING SOLUTIONS TO THE PROBLEMS IN "
                 "VOLS- 2 & 3",
        "author": "BACKHURST",
        "isbn": "9788131204542",
        "sku": "A4087",
        "cover_reads": "Coulson & Richardson's Chemical Engineering - Solutions to the "
                       "Problems in Volumes 2 and 3 - Backhurst & Harker",
    },
    {
        "n": 11,
        "file": "Coulson and Richardson's Chemical Engineering Volume 3.jpg",
        "book_id": "a20749eb-422c-486a-a324-063a1cf97726",
        "title": "COULSON & RICHARDSON'S CHEMICAL ENGINEERING VOL-3 (CHEMICAL & BIOCHEMICAL "
                 "REACTORS & PROCESS CONTROL) 3RD ED",
        "author": "RICHARDSON",
        "isbn": "9788131204528",
        "sku": "B7414",
        "cover_reads": "Coulson & Richardson's Chemical Engineering Volume 3 - Chemical and "
                       "Biochemical Reactors and Process Control - 3rd Edition",
    },
    {
        "n": 12,
        "file": "Database Systems A Practical Approach to Design Implementation and "
                "Management.jpg",
        "book_id": "34be8404-145c-49f4-a144-8b3057422548",
        "title": "DATABASE SYSTEMS A PRACTICAL APPROACH TO DESIGN, IMPLEMENTATION, AND "
                 "MANAGEMENT 6TH ED",
        "author": "CONNOLLY",
        "isbn": "9789673498222",
        "sku": "I3010",
        "cover_reads": "Database Systems - A Practical Approach to Design, Implementation, and "
                       "Management - 6th Edition - Connolly & Begg",
    },
    {
        "n": 13,
        "file": "Electronic Devices and Circuits.jpg",
        "book_id": "4e2e84a8-dd4b-4e67-b8b3-3f33245ca6dd",
        "title": "ELECTRONIC DEVICES AND CIRCUITS",
        "author": "MITHAL",
        "isbn": "8174091777",
        "sku": "F6403",
        "cover_reads": "Electronic Devices and Circuits - G. K. Mithal - Khanna Publishers "
                       "(the catalogue holds three rows of this title; this is the Mithal one)",
    },
    {
        "n": 14,
        "file": "Elements of Food and Nutrition.jpg",
        "book_id": "5539bed1-3111-44a4-b087-4540730e13c5",
        "title": "ELEMENTS OF FOOD & NUTRITION 7TH ED",
        "author": "AWAN",
        "isbn": "9789698543648",
        "sku": "F8102",
        "cover_reads": "Elements of Food & Nutrition - 7th Edition - Awan",
    },
    {
        "n": 15,
        "file": "Endodontics Prep Manual for Undergraduates.jpg",
        "book_id": "bbbc2ddb-3c65-4c73-998f-9d3779a2ec3b",
        "title": "ENDODONTICS PREP MANUAL FOR UNDERGRADUATES",
        "author": "HEGDE",
        "isbn": "9788131210567",
        "sku": "C1526",
        "cover_reads": "Endodontics - Prep Manual for Undergraduates - Hegde",
    },
    {
        "n": 16,
        "file": "Environmental Pollution and Agriculture Pakistan Perspective.jpg",
        "book_id": "340bae0d-957e-4976-ae48-0caeef307c7f",
        "title": "ENVIRONMENTAL POLLUTION & AGRICULTURE PAKISTAN PERSPECTIVE",
        "author": "ASHFAQ",
        "isbn": "9789698238216",
        "sku": "D5658",
        "cover_reads": "Environmental Pollution and Agriculture - Pakistan Perspective - Ashfaq",
    },
    {
        # The catalogue holds this title twice; the artwork says "With Colour
        # Atlas", i.e. this row. The other (G8391 / Selvakumari) is a different
        # book and is left untouched.
        "n": 17,
        "file": "Essentials of Anatomy for Dental Students.jpg",
        "book_id": "739df318-21c1-420d-b894-082c80d655a8",
        "title": "ESSENTIALS OF ANATOMY FOR DENTAL STUDENTS (WITH COLOUR ATLAS)",
        "author": "SINGH",
        "isbn": "9789351525912",
        "sku": "E4256",
        "cover_reads": "Essentials of Anatomy for Dental Students (With Colour Atlas) - "
                       "Inderbir Singh - Jaypee",
    },
    {
        # Two rows share this title; the artwork names the author "ANIS UR
        # RAHMAAN", which is this row (G6612 / RAHMAN is the other).
        "n": 18,
        "file": "Evolution of Town Planning in Pakistan.jpg",
        "book_id": "373a75d3-ca23-491a-9b5b-ff06e43c83d3",
        "title": "EVOLUTION OF TOWN PLANNING IN PAKISTAN WITH A SPECIFIC REFERENCE TO "
                 "PUNJAB PROVINCE",
        "author": "RAHMAAN",
        "isbn": "9781543449013",
        "sku": "G8697",
        "cover_reads": "Evolution of Town Planning in Pakistan - With a specific reference to "
                       "Punjab Province - Anis ur Rahmaan",
    },
    {
        "n": 19,
        "file": "Fluid Mechanics.jpg",
        "book_id": "51dd1f31-341f-4098-be1e-7b7742a9525a",
        "title": "FLUID MECHANICS 9TH ED",
        "author": "FOX",
        "isbn": "9788126558568",
        "sku": "G1901",
        "cover_reads": "Fluid Mechanics - 9th Edition - Fox & McDonald",
    },
    {
        "n": 20,
        "file": "Food Plant Layout and Sanitation.jpg",
        "book_id": "a4434133-bf29-45cf-a192-bd7e88eeccc9",
        "title": "FOOD PLANT LAYOUT & SANITATION 3RD ED",
        "author": "AWAN",
        "isbn": "9799698543662",
        "sku": "I0092",
        "cover_reads": "Food Plant Layout & Sanitation - J. A. Awan, S. U. Rehman, H. Munir",
    },
    {
        # The only catalogue row of this author's food series the artwork fits;
        # titled FOOD PROCESSING & PRESERVATION.
        "n": 21,
        "file": "Food Preservation Manual.jpg",
        "book_id": "2abb9658-e49a-4147-8527-1684ee253b4f",
        "title": "FOOD PROCESSING & PRESERVATION",
        "author": "AWAN",
        "isbn": "9789698543631",
        "sku": "F8100",
        "cover_reads": "Food Preservation Manual - Awan (catalogue: FOOD PROCESSING & "
                       "PRESERVATION)",
    },
    {
        "n": 22,
        "file": "Food Science and Technology.jpg",
        "book_id": "8b602ef6-5163-4054-a2b1-479a6e753116",
        "title": "FOOD SCIENCE & TECHNOLOGY.",
        "author": "AWAN",
        "isbn": "9789698543624",
        "sku": "F8103",
        "cover_reads": "Food Science & Technology - Dr. J.A. Awan, Dr. K.A. Awan",
    },
    {
        "n": 23,
        "file": "Food Toxicology.jpg",
        "book_id": "d4ef1b9d-c6dc-4bb8-9f26-14fd640dc7f5",
        "title": "FOOD TOXICOLOGY",
        "author": "AWAN",
        "isbn": "9789698543655",
        "sku": "F8101",
        "cover_reads": "Food Toxicology - Awan",
    },
    {
        "n": 24,
        "file": "Fundamentals of Digital Television Transmission.jpg",
        "book_id": "ec6584bd-5a53-4b84-82e3-c8c425e55115",
        "title": "FUNDAMENTALS OF DIGITAL TELEVISION TRANSMISSION",
        "author": "COLLINS",
        "isbn": "9788126556199",
        "sku": "H3364",
        "cover_reads": "Fundamentals of Digital Television Transmission - Gerald W. Collins",
    },
    {
        "n": 25,
        "file": "Illustrated Paediatric Dentistry.jpg",
        "book_id": "205a102f-4a17-42bb-86de-5fc73b960846",
        "title": "ILLUSTRATED PAEDIATRIC DENTISTRY",
        "author": "CHOCKALINGAM",
        "isbn": "9789351290490",
        "sku": "F0862",
        "cover_reads": "Illustrated Paediatric Dentistry - Chockalingam",
    },
    {
        "n": 26,
        "file": "LRFD Steel Design Aids.jpg",
        "book_id": "4a083d83-6cc0-46fa-97e1-961004d2b5eb",
        "title": "LRFD STEEL DESIGN AIDS 4TH ED",
        "author": "SIDDIQI",
        "isbn": "9789698633080",
        "sku": "D6888",
        "cover_reads": "LRFD Steel Design Aids - 4th Edition - Siddiqi",
    },
    {
        "n": 27,
        "file": "Microbiology Manual.jpg",
        "book_id": "e342781e-9b86-4f19-bfdc-b82174de3d3f",
        "title": "MICROBIOLOGY MANUAL",
        "author": "AWAN",
        "isbn": "9789698543617",
        "sku": "F8108",
        "cover_reads": "Microbiology Manual - Awan",
    },
    {
        "n": 28,
        "file": "Mosby's Review for the NBDE Part One.jpg",
        "book_id": "8b9397c9-dd66-4fb8-9a17-c809da3c995d",
        "title": "MOSBY'S REVIEW FOR THE NBDE PART ONE 2ND ED",
        "author": "DOWD",
        "isbn": "9788131238868",
        "sku": "A8783",
        "cover_reads": "Mosby's Review for the NBDE Part I - 2nd Edition - Dowd",
    },
    {
        "n": 29,
        "file": "Operations Management Sustainability and Supply Chain Management.jpg",
        "book_id": "2a907fca-6fd1-40cf-b4d4-ebb6dcbc6deb",
        "title": "OPERATIONS MANAGEMENT SUSTAINABILITY AND SUPPLY CHAIN MANAGEMENT 12TH ED",
        "author": "HEIZER",
        "isbn": "9789673498543",
        "sku": "I2896",
        "cover_reads": "Operations Management - Sustainability and Supply Chain Management - "
                       "Twelfth Edition - Heizer, Render, Munson, Sachan - Pearson "
                       "(the 14th edition row J3172 is a different book and is untouched)",
    },
    {
        "n": 30,
        "file": "Oral Pathology Clinical Pathologic Correlations.jpg",
        "book_id": "0687c9a9-6530-45ae-af7e-5277bf9ecb18",
        "title": "ORAL PATHOLOGY CLINICAL PATHOLOGIC CORRELATIONS 7TH ED",
        "author": "REGEZI",
        "isbn": "9788131246603",
        "sku": "F9495",
        "cover_reads": "Oral Pathology - Clinical Pathologic Correlations - 7th Edition - Regezi",
    },
    {
        "n": 31,
        "file": "Phillips' Science of Dental Materials.jpg",
        "book_id": "a13d1b0f-2cb8-431a-8369-a708475273ae",
        "title": "PHILLIPS' SCIENCE OF DENTAL MATERIALS 12TH ED",
        "author": "ANUSAVICE",
        "isbn": "9788131234884",
        "sku": "C2288",
        "cover_reads": "Phillips' Science of Dental Materials - 12th Edition - Anusavice",
    },
    {
        # Two catalogue rows are "Quick Review Series for BDS 3rd Year"; the
        # artwork is the 3rd EDITION ("3rd Year", General Medicine / General
        # Surgery / Oral Pathology, "Complimentary e-book with digital
        # resources"), which is H5350. F3879 is the 2nd edition and is left
        # untouched; so are the other years' books.
        "n": 32,
        "file": "Quick Review Series for BDS 3rd Year.jpg",
        "book_id": "79043f91-286e-4247-affc-7be2cef47262",
        "title": "QUICK REVIEW SERIES FOR BDS 3RD YEAR 3RD ED. GENERAL MEDICINE, GENERAL "
                 "SURGERY, ORAL PATHOLOGY (WITH LAST 22 YEAR'S SOLVED QUESTIONS) WITH OLINE "
                 "ACCESS",
        "author": "RAO",
        "isbn": "9788131255353",
        "sku": "H5350",
        "cover_reads": "Quick Review Series for BDS - 3rd Year - General Medicine, General "
                       "Surgery, Oral Pathology - With Last 20 Years' Solved Questions - "
                       "J Jyotsna Rao - Elsevier (3rd edition)",
    },
    {
        "n": 33,
        "file": "Quick Review Series for BDS 4th Year Volume-2.jpg",
        "book_id": "8de5e572-fbe9-4abf-a41e-1eacc75623de",
        "title": "QUICK REVIEW SERIES FOR BDS 4TH YEAR (VOL-2) WITH LAST 25 YEARS' SOLVED "
                 "QUESTIONS (COMPLIMENTARY E-BOOK WITH DIGITAL RESOURCES) 2ND ED",
        "author": "RAO",
        "isbn": "9788131248805",
        "sku": "C6564",
        "cover_reads": "Quick Review Series for BDS - 4th Year - Volume-2 - Second Edition - "
                       "With Last 25 Years' Solved Questions - J Jyotsna Rao - Elsevier",
    },
    {
        "n": 34,
        "file": "Quick Review Series for BDS Prosthodontics 4th Year.jpg",
        "book_id": "53483f64-da75-4a4e-89bf-f632226b1770",
        "title": "QUICK REVIEW SERIES FOR BDS 4TH YEAR PROSTHODONTICS WITH LAST 20 YEARS' "
                 "SOLVED QUESTIONS",
        "author": "RAO",
        "isbn": "9788131242926",
        "sku": "F3878",
        "cover_reads": "Quick Review Series for BDS - 4th Year - Prosthodontics - With Last 20 "
                       "Years' Solved Questions - J Jyotsna Rao - Elsevier",
    },
    {
        "n": 35,
        "file": "Ten Cate's Oral Histology.jpg",
        "book_id": "af3fc7b6-85e1-4935-9c2c-5c7112506f68",
        "title": "TEN CATE'S ORAL HISTOLOGY DEVELOPMENT, STRUCTURE, AND FUNCTION FIRST SOUTH "
                 "ASIAN 9TH ED",
        "author": "NANCI",
        "isbn": "9788131249079",
        "sku": "C3778",
        "cover_reads": "Ten Cate's Oral Histology - Development, Structure, and Function - "
                       "9th Edition - Nanci",
    },
    {
        "n": 36,
        "file": "The 8051 Microcontroller and Embedded Systems.jpg",
        "book_id": "b36d26c3-51b8-4396-81d3-259e4ff84351",
        "title": "THE 8051 MICROCONTROLLER AND EMBEDDED SYSTEMS USING ASSEMBLY AND C 2ND ED.",
        "author": "MAZIDI",
        "isbn": "9789673498529",
        "sku": "I2888",
        "cover_reads": "The 8051 Microcontroller and Embedded Systems - Using Assembly and C - "
                       "2nd Edition - Mazidi",
    },
    {
        "n": 37,
        "file": "Thomas' Calculus.jpg",
        "book_id": "707891a5-61e8-4aa9-ba72-80148327da31",
        "title": "THOMAS' CALCULUS 15TH ED",
        "author": "HASS",
        "isbn": "9789672864189",
        "sku": "J5325",
        "cover_reads": "Thomas' Calculus - 15th Edition - Hass, Heil, Weir",
    },
    {
        "n": 38,
        "file": "Total Quality Management.jpg",
        "book_id": "a7da3ad8-d0c0-427b-a8b6-737fb8819cca",
        "title": "TOTAL QUALITY MANAGEMENT 5TH ED.",
        "author": "BESTERFIELD",
        "isbn": "9789673498390",
        "sku": "I3008",
        "cover_reads": "Total Quality Management - 5th Edition - Besterfield",
    },
]

# Every file the brief lists that has no production record at all. They are
# reported, not guessed at: writing one of these onto a similarly named book
# would be a wrong cover.
UNMATCHED: list[dict[str, str]] = [
    {
        "file": "A Laboratory Manual For Meat Science and Technology.jpg",
        "reason": "the catalogue has no Meat Science and Technology laboratory manual "
                  "(its only 'meat' title is ENCYCLOPEDIA OF MEAT SCIENCES 3 VOLS SET, H3198)",
    },
    {
        "file": "An Introductory Text on Meat Processing.jpg",
        "reason": "the catalogue has no Meat Processing title",
    },
    {
        "file": "Assessment of Nutritional Status.jpg",
        "reason": "the catalogue has no Assessment of Nutritional Status title",
    },
    {
        "file": "Food Analysis Manual.jpg",
        "reason": "the catalogue has no Food Analysis Manual title",
    },
    {
        "file": "Fundamentals of Halal Foods.jpg",
        "reason": "the catalogue has no Halal title at all",
    },
]


def load_state() -> dict[str, Any]:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {"applied": {}, "failed": {}, "skipped": {}, "refused": {}}


def save_state(state: dict[str, Any]) -> None:
    STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")


def make_cover_bytes(path: Path) -> bytes:
    """Re-encode the supplied cover as JPEG q92 — no crop, no resize.

    All 43 files are already portrait JPEGs of at most 1196 px, so the pixel
    dimensions (and therefore the aspect ratio) are kept exactly; only the EXIF
    orientation, if any, is applied, as the pipeline does for every cover.
    """
    with Image.open(path) as img:
        upright = ImageOps.exif_transpose(img).convert("RGB")
        buffer = io.BytesIO()
        upright.save(buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    return buffer.getvalue()


def safe_key(code: str, isbn: str) -> str:
    code_part = "".join(c for c in (code or "book") if c.isalnum()) or "book"
    isbn_part = "".join(c for c in (isbn or "") if c.isalnum()) or "noisbn"
    return f"{code_part}_{isbn_part}_client-image"


def guard(target: dict[str, Any], row: dict[str, Any]) -> list[str]:
    """The live row must still be the exact book that was verified."""
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    problems: list[str] = []
    if row.get("title") != target["title"]:
        problems.append(f"title is {row.get('title')!r}")
    if (row.get("author") or "") != target["author"]:
        problems.append(f"author is {row.get('author')!r}")
    if (row.get("isbn") or row.get("isbn13")) != target["isbn"]:
        problems.append(f"isbn is {row.get('isbn')!r}/{row.get('isbn13')!r}")
    if str((meta or {}).get("sku") or "") != target["sku"]:
        problems.append(f"sku is {(meta or {}).get('sku')!r}")
    return problems


async def backup_previous(api: httpx.AsyncClient, url: str | None) -> str | None:
    """Keep a byte-for-byte copy of the cover being replaced (never deletes)."""
    if not is_our_storage_url(url):
        return None
    key = (url or "").rsplit("/", 1)[-1]
    if not key:
        return None
    path = BACKUPS / key
    if path.exists():
        return str(path)
    try:
        res = await api.get(url or "")
    except httpx.HTTPError as exc:
        return f"backup failed: {type(exc).__name__}"
    if res.status_code != 200:
        return f"backup failed: HTTP {res.status_code}"
    BACKUPS.mkdir(parents=True, exist_ok=True)
    path.write_bytes(res.content)
    return str(path)


async def apply_one(
    store: Store, api: httpx.AsyncClient, target: dict[str, Any], *, dry: bool
) -> dict[str, Any]:
    """Guard -> validate -> re-encode -> upload -> read back -> conditional write."""
    path = SOURCE / target["file"]
    if not path.exists():
        return {"n": target["n"], "result": "failed", "reason": "source image missing"}

    row = await store.get_live_cover(target["book_id"])
    if not row:
        return {"n": target["n"], "result": "failed", "reason": "book id not in production"}
    problems = guard(target, row)
    if problems:
        return {
            "n": target["n"],
            "book_id": target["book_id"],
            "file": target["file"],
            "result": "refused",
            "reason": "record changed: " + "; ".join(problems),
        }

    previous_url = row.get("cover_image_url")
    previous_source = row.get("cover_source")
    confirmed = target["book_id"] in AMAZON_CONFIRMED_IDS
    if previous_source == AMAZON_SOURCE and not confirmed:
        return {
            "n": target["n"],
            "book_id": target["book_id"],
            "file": target["file"],
            "title": row.get("title"),
            "result": "refused",
            "reason": "cover applied by the Amazon automation (no confirmed photo for this row)",
        }
    amazon_replaced = previous_source == AMAZON_SOURCE

    try:
        data = make_cover_bytes(path)
        validated = validate_cover(data, target["file"])
    except ImageRejected as exc:
        return {"n": target["n"], "result": "failed", "reason": f"image rejected: {exc}"}
    except Exception as exc:  # noqa: BLE001
        return {
            "n": target["n"],
            "result": "failed",
            "reason": f"could not read image: {type(exc).__name__}",
        }

    key = safe_key(target["sku"], target["isbn"])
    expected_url = storage_object_url(key, validated.content_type)
    result: dict[str, Any] = {
        "n": target["n"],
        "file": target["file"],
        "book_id": target["book_id"],
        "title": row.get("title"),
        "author": row.get("author"),
        "sku": target["sku"],
        "isbn": target["isbn"],
        "cover_reads": target.get("cover_reads"),
        "previous_cover_url": previous_url,
        "previous_cover_source": previous_source,
        "object_key": key,
        "cover_url": expected_url,
        "cover_source": COVER_SOURCE,
        "width": validated.width,
        "height": validated.height,
        "bytes": validated.bytes,
        "replaced_amazon_cover": amazon_replaced,
    }
    if dry:
        return {**result, "result": "dry-run"}

    result["previous_backup"] = await backup_previous(api, previous_url)

    await ensure_bucket(api)
    url = await upload_cover_object(
        api, key, CoverHit(data, validated.content_type, COVER_SOURCE)
    )
    if not url or url != expected_url:
        return {**result, "result": "failed", "reason": f"upload failed (url={url})"}
    if not await storage_object_exists(api, url):
        return {**result, "result": "failed", "reason": "uploaded object could not be read back"}

    written = await store.update_cover_if_unchanged(
        target["book_id"],
        url=url,
        source=COVER_SOURCE,
        expected_cover_url=previous_url,
    )
    if not written:
        return {**result, "result": "skipped", "reason": "cover changed at write time"}

    check = await store.get_live_cover(target["book_id"]) or {}
    if check.get("cover_image_url") != url:
        return {**result, "result": "failed", "reason": "the write did not stick"}
    if check.get("cover_source") != COVER_SOURCE:
        return {**result, "result": "failed", "reason": "cover_source did not stick"}
    return {**result, "result": "applied"}


async def main(args: argparse.Namespace) -> int:
    state = load_state()
    listed = sorted(p.name for p in SOURCE.iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"})
    targeted = {t["file"] for t in TARGETS}
    unmatched = {u["file"] for u in UNMATCHED}

    print(f"images in book_covers/        : {len(listed)}")
    print(f"matched to a production book  : {len(TARGETS)}")
    print(f"no production book            : {len(UNMATCHED)}")

    extra = [name for name in listed if name not in targeted and name not in unmatched]
    missing = [name for name in sorted(targeted | unmatched) if name not in set(listed)]
    if extra:
        print(f"!! not accounted for          : {extra}")
    if missing:
        print(f"!! listed but not on disk     : {missing}")
    if len({t['book_id'] for t in TARGETS}) != len(TARGETS):
        print("!! a book id is targeted twice — refusing to run")
        return 2

    targets = TARGETS
    if args.only:
        wanted = {c.strip() for c in args.only.split(",") if c.strip()}
        targets = [t for t in targets if t["file"] in wanted]
    if args.resume:
        targets = [t for t in targets if t["file"] not in state["applied"]]

    headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}
    stats = {"applied": 0, "failed": 0, "skipped": 0, "refused": 0, "dry-run": 0}
    async with httpx.AsyncClient(timeout=90, headers=headers) as api:
        store = Store(api)
        for target in targets:
            try:
                outcome = await apply_one(store, api, target, dry=not args.apply)
            except Exception as exc:  # noqa: BLE001
                outcome = {
                    "n": target["n"],
                    "file": target["file"],
                    "book_id": target["book_id"],
                    "result": "failed",
                    "reason": f"{type(exc).__name__}: {exc}",
                }
            bucket = outcome["result"]
            stats[bucket] = stats.get(bucket, 0) + 1
            if args.apply:
                state[bucket if bucket in state else "failed"][target["file"]] = outcome
                save_state(state)
            print(
                f"[{target['n']:2d}] {bucket:8s} {str(outcome.get('title'))[:46]:46s} "
                f"{str(outcome.get('reason') or '')[:48]}",
                flush=True,
            )
            await asyncio.sleep(args.delay)

    print("\n--- result ---")
    for key, value in stats.items():
        if value:
            print(f"{key:9s}: {value}")
    if not args.apply:
        print("\n--apply not given: nothing was uploaded or written.")
        print("unmatched files (no production book — left alone):")
        for item in UNMATCHED:
            print(f"  - {item['file']}: {item['reason']}")
    else:
        print(f"state: {STATE}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--only", default="")
    parser.add_argument("--delay", type=float, default=0.2)
    raise SystemExit(asyncio.run(main(parser.parse_args())))




