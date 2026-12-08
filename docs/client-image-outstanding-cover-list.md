# Client-supplied photographs — complete outstanding cover list

Read-only investigation. **No production change was made**: nothing uploaded,
no database record touched, no existing cover replaced.

Sources: `docs/client-image-cover-update-report.md`,
`docs/client-image-book-matching-report.md`, the matching/apply state files and
live catalogue queries for the book each photograph shows.

## Reconciliation

| Measure | Count |
|---|---:|
| Total original photographs | **98** |
| Applied and verified (48 earlier + 25 latest) | **73** |
| Outstanding records (this list) | **21** |
| Redundant duplicates of already-covered books | 4 |

`73` applied + `21` outstanding + `4` duplicate = `98` photographs.

### Breakdown of the outstanding records

| Category | Count |
|---|---:|
| Incorrect proposed match (photo is a different book) | 9 |
| Image-validation rejection (landscape) | 4 |
| Ambiguous match (two catalogue records fit) | 5 |
| Book not in the catalogue | 3 |
| **Total** | **21** |

## Outstanding records

| # | Photo filename | Actual book shown in photo | Proposed catalogue book | Correct catalogue book, if identified | ISBN | Book CODE | Current cover status | Exact issue | Required action |
|---|---|---|---|---|---|---|---|---|---|
| 1 | `WhatsApp Image 2026-12-08 at 8.47.11 PM.jpeg` | QUICK REVIEW SERIES FOR BDS 4TH YEAR ORTHODONTICS (J JYOTS | QUICK REVIEW SERIES FOR BDS 4TH YEAR ORTHODONT | QUICK REVIEW SERIES FOR BDS 4TH YEAR ORTHODONTICS WI | 9788131237311 | A1371 | client-image / has cover | book already carries a verified client cover from photo 8.47.30 PM; no action needed | none — this book is already covered by another photo in the batch |
| 2 | `WhatsApp Image 2026-12-08 at 8.47.15 PM (2).jpeg` | QUICK REVIEW SERIES FOR BDS 2ND YEAR WITH LAST 25 YEARS' S | PATHOLOGY ILLUSTRATED WITH ONLINE ACCESS 8TH E | QUICK REVIEW SERIES FOR BDS 2ND YEAR WITH LAST 25 YE | 9788131244456 | — (no CODE in metadata) | amazon-isbn / has cover | OCR reads 'BDS 2ND YEAR … LAST 25 YEARS … 3RD EDITION'; one catalogue record matches all three  | re-map the photo to the correct record, then apply it |
| 3 | `WhatsApp Image 2026-12-08 at 8.47.18 PM.jpeg` | QUICK REVIEW SERIES FOR BDS 4TH YEAR (VOL-2) WITH LAST 25  | TEXTBOOK OF ENDODONTICS WITH CD | QUICK REVIEW SERIES FOR BDS 4TH YEAR (VOL-2) WITH LA | 9788131248805 | — (no CODE in metadata) | amazon-isbn / has cover | OCR reads 'QUICK REVIEW SERIES BDS 4TH YEAR VOLUME 2'; VOL-2 record exists, VOL-1 is 9788131248 | re-map the photo to the correct record, then apply it |
| 4 | `WhatsApp Image 2026-12-08 at 8.47.23 PM.jpeg` | ENDODONTICS PRINCIPLES AND PRACTICE (SHENOY / KUNDABALA) | ENDODONTICS PRINCIPLES AND PRACTICE (COMPLIMEN | not resolvable — three catalogue records share this  | 9788131244487 / 9788131238899 / 9780443118852 | F9496 / E2510 / K2142 | amazon-isbn / has cover | OCR prints 'SHENOY KUNDABALA' but no edition; 3 records exist (one 5th ed, one 7th ed) | re-map the photo to the correct record, then apply it |
| 5 | `WhatsApp Image 2026-12-08 at 8.47.29 PM (2).jpeg` | QUICK REVIEW SERIES FOR BDS 1ST YEAR WITH LAST 25 YEARS' S | QUICK REVIEW SERIES FOR BDS 3RD YEAR 3RD ED. G | QUICK REVIEW SERIES FOR BDS 1ST YEAR WITH LAST 25 YE | 9788131244432 | — (no CODE in metadata) | client-image / has cover | OCR reads 'BDS 1ST YEAR … LAST 25 YEARS … 3RD EDITION'; proposed record was BDS 3RD YEAR | re-map the photo to the correct record, then apply it |
| 6 | `WhatsApp Image 2026-12-08 at 8.47.32 PM.jpeg` | CONCISE PROSTHODONTICS 2ND ED (PRAKASH / GUPTA) | CONCISE PROSTHODONTICS (COMPLIMENTARY E-BOOK W | CONCISE PROSTHODONTICS (COMPLIMENTARY E-BOOK…) 2ND E | 9788131248782 | F4819 | client-image / has cover | correct record already carries a verified client cover from photo 8.47.07 PM | none — this book is already covered by another photo in the batch |
| 7 | `WhatsApp Image 2026-12-08 at 8.47.59 PM.jpeg` | CRYPTOGRAPHY AND NETWORK SECURITY: PRINCIPLES AND PRACTICE | PRINCIPLES OF HORTICULTURE 8TH ED | CRYPTOGRAPHY AND NETWORK SECURITY PRINCIPLES AND PRA | 9789672864158 | — (no CODE in metadata) | amazon-isbn / has cover | OCR names the subject and author; the record exists and is not the proposed horticulture title | re-map the photo to the correct record, then apply it |
| 8 | `WhatsApp Image 2026-12-08 at 8.48.13 PM (1).jpeg` | PRINCIPLES OF SIGNAL PROCESSING AND LINEAR SYSTEMS (B P LA | PRINCIPLES OF LINEAR SYSTEMS AND SIGNALS 2ND E | PRINCIPLES OF SIGNAL PROCESSING AND LINEAR SYSTEMS | 9780198062288 | — (no CODE in metadata) | amazon-isbn / has cover | OCR title matches a distinct catalogue record; the proposal was a different Lathi title | re-map the photo to the correct record, then apply it |
| 9 | `WhatsApp Image 2026-12-08 at 8.48.14 PM.jpeg` | MICROWAVE ENGINEERING (V KRISHNAMURTHI) | MICROWAVE ENGINEERING | MICROWAVE ENGINEERING | 9789388178723 | H2870 | client-image / has cover | the same book already got a verified client cover from 8.48.13 PM (2) | none — duplicate photo; the book's cover is already applied |
| 10 | `WhatsApp Image 2026-12-08 at 8.47.37 PM (1).jpeg` | BUILDING CONSTRUCTION METRIC (VOLUME-3) 5TH ED — W B McKay | BUILDING CONSTRUCTION METRIC (VOLUME-3) 5TH ED | — | — | D9087 | amazon-isbn / has cover | landscape photograph, ratio 1.37 (cover rule allows 0.45–1.05) | re-photograph the book in portrait (long edge > width), then apply |
| 11 | `WhatsApp Image 2026-12-08 at 8.47.56 PM (1).jpeg` | OBJECT-ORIENTED PROGRAMMING IN C++ 4TH ED — Robert Lafore | OBJECT-ORIENTED PROGRAMMING IN C++ 4TH ED | — | — | I2901 | no source / has cover | landscape photograph, ratio 1.36 (cover rule allows 0.45–1.05) | re-photograph the book in portrait (long edge > width), then apply |
| 12 | `WhatsApp Image 2026-12-08 at 8.48.03 PM.jpeg` | BUILDING CONSTRUCTION METRIC (VOLUME-1) 5TH ED — W B McKay | BUILDING CONSTRUCTION METRIC (VOLUME-1) .5TH E | — | — | D1444 | client-excel / has cover | landscape photograph, ratio 1.33 (cover rule allows 0.45–1.05) | re-photograph the book in portrait (long edge > width), then apply |
| 13 | `WhatsApp Image 2026-12-08 at 8.48.05 PM.jpeg` | BUILDING CONSTRUCTION METRIC (VOLUME-2) 4TH ED — W B McKay | BUILDING CONSTRUCTION METRIC (VOLUME-2) 4TH ED | — | — | D9086 | amazon-isbn / has cover | landscape photograph, ratio 1.34 (cover rule allows 0.45–1.05) | re-photograph the book in portrait (long edge > width), then apply |
| 14 | `WhatsApp Image 2026-12-08 at 8.47.35 PM (1).jpeg` | O 3TH EDITION DISCRETE TIME SIGNAL PROCESSING ALAN V OPPEN | DISCRETE-TIME SIGNAL PROCESSING 3RD ED | I2903 (9789673498239) — DISCRETE-TIME SIGNAL PROCESS | — | I2903 | no source / has cover | OCR prints '3TH EDITION'. I2903 is the 3rd edition and J6071 the 2nd — the printed edition numb | confirm the printed edition/part on the physical copy, then apply to that record |
| 15 | `WhatsApp Image 2026-12-08 at 8.47.40 PM.jpeg` | EDITION GLOBAL EDITION MAN MALAY ELECTRONICS FUNDAMENTALS  | ELECTRONICS FUNDAMENTALS: CIRCUITS, DEVICES &  | K0190 (9789672864417) — PEARSON MALAYSIA printing | — | J5696 | amazon-isbn / has cover | OCR prints 'GLOBAL EDITION MAN MALAY'. K0190 is published by PEARSON MALAYSIA; J5696 by PEARSON | confirm the printed edition/part on the physical copy, then apply to that record |
| 16 | `WhatsApp Image 2026-12-08 at 8.47.48 PM (1).jpeg` | CONCRETE STRUCTURES PART I 4TH EDITION ZAHID AHMAD SIDDIQI | CONCRETE STRUCTURES PART-I 4TH ED | I1843 (9789698633165) — CONCRETE STRUCTURES PART-I 4 | — | I1843 | google / has cover | OCR prints 'PART I'. Two separate records exist (PART-I and PART-II); the printed part number a | confirm the printed edition/part on the physical copy, then apply to that record |
| 17 | `WhatsApp Image 2026-12-08 at 8.47.48 PM.jpeg` | CONCRETE STRUCTURES PART II 4TH EDITION ZAHID AHMAD SIDDIQ | CONCRETE STRUCTURES PART-II 4TH ED | I1842 (9789698633172) — CONCRETE STRUCTURES PART-II  | — | I1842 | google / has cover | OCR prints 'PART II'. The printed part number alone resolves it. | confirm the printed edition/part on the physical copy, then apply to that record |
| 18 | `WhatsApp Image 2026-12-08 at 8.47.57 PM.jpeg` | UONIPE GLOBAL STAN EDITION DIGITAL DESIGN WITH AN INTRODUC | DIGITAL DESIGN WITH AN INTRODUCTION TO THE VER | needs the printed edition/year to choose between J53 | — | J5332 | openlibrary / has cover | OCR prints 'SIX THEDITION' (6th) but neither record states an edition; the distinguishing axis  | confirm the printed edition/part on the physical copy, then apply to that record |
| 19 | `WhatsApp Image 2026-12-08 at 8.47.34 PM (1).jpeg` | ACCORDING TO THE NEW SYLLABUS QUANTITY SURVEYING CIVIL 232 | SURVEYING (VOLUME-1) 4TH ED | — | — | E1703 | amazon-isbn / has cover | the book printed on this photograph has no catalogue record | add the book to the catalogue first (or discard the photo) |
| 20 | `WhatsApp Image 2026-12-08 at 8.47.47 PM (1).jpeg` | PRINCIPLES OF LINEAR SYSTEMS AND SIGNALS 2ND ED INTERNATIO | PRINCIPLES OF LINEAR SYSTEMS AND SIGNALS 2ND E | PRINCIPLES OF LINEAR SYSTEMS AND SIGNALS 2ND ED INTE | 9780198062271 | — (no CODE in metadata) | amazon-isbn / has cover | matcher said 'not found', but the record exists and its title matches the OCR word for word | apply to 9780198062271 — the book was present all along (matcher false negative) |
| 21 | `WhatsApp Image 2026-12-08 at 8.47.57 PM (1).jpeg` | FUNDAMENTALS OF DATABASE SYSTEMS 7TH ED (ELMASRI / NAVATHE | PRACTICE TESTS PLUS WITH KEY FROM THE TEST DEV | FUNDAMENTALS OF DATABASE SYSTEMS 7TH ED | 9789673498413 | — (no CODE in metadata) | openlibrary / has cover | matcher said 'not found', but the record exists; OCR prints '7TH EDITION' and 'ELMASRI' | apply to 9789673498413 — the book was present all along (matcher false negative) |

## Why the four landscape photographs fail

These are **orientation** problems, not quality problems. Each image is a sharp,
complete photograph of the book, but the phone was held sideways, so the frame is
wider than it is tall:

| Photo | Pixels | Ratio | Verdict |
|---|---|---|---|
| `WhatsApp Image 2026-12-08 at 8.47.37 PM (1).jpeg` | 1600x1172 | 1.365 | landscape — fails the 0.45–1.05 cover rule |
| `WhatsApp Image 2026-12-08 at 8.47.56 PM (1).jpeg` | 1600x1175 | 1.362 | landscape — fails the 0.45–1.05 cover rule |
| `WhatsApp Image 2026-12-08 at 8.48.03 PM.jpeg` | 1600x1199 | 1.334 | landscape — fails the 0.45–1.05 cover rule |
| `WhatsApp Image 2026-12-08 at 8.48.05 PM.jpeg` | 1520x1136 | 1.338 | landscape — fails the 0.45–1.05 cover rule |

The project's `validate_cover` requires width/height between 0.45 and 1.05 so a
cover is never published stretched or sideways. Rotating these 90° would satisfy
the rule, but that needs a human decision on the intended orientation — the
automation does not guess. **Re-photographing in portrait is the cleanest fix.**

## What each ambiguous case needs to be resolved

| Photo | Records in play | Evidence already visible | What is still needed |
|---|---|---|---|
| `8.47.35 PM (1)` | I2903 (3rd ed) vs J6071 (2nd ed) | OCR prints **'3TH EDITION'** | confirmation that the printed edition is the 3rd, not the 2nd |
| `8.47.40 PM` | J5696 (Pearson Education) vs K0190 (Pearson Malaysia) | OCR prints **'MAN MALAY'**, matching a Malaysia printing | the imprint line on the title page |
| `8.47.48 PM (1)` | I1843 (Part-I) vs I1842 (Part-II) | OCR prints **'PART I'** | nothing further — the part number resolves it |
| `8.47.48 PM` | I1842 (Part-II) vs I1843 (Part-I) | OCR prints **'PART II'** | nothing further — the part number resolves it |
| `8.47.57 PM` | J5332 (Pearson Malaysia) vs H2058 (Pearson Education) | OCR prints **'SIX THEDITION'**; neither record states an edition | the edition and imprint printed on the physical copy |

Note that four of the five ambiguous pairs are **already separable from the OCR**
text; the matcher scored them too conservatively. Only `8.47.57 PM` genuinely needs
information the photograph does not show.

## Discrepancies found in the original reports

| # | Claim in the reports | What the evidence shows |
|---|---|---|
| 1 | Update report lists **1** rejected image under "Failed or rejected (1)" | **4** photographs were rejected by the image validator: that one plus the three *Building Construction Metric* landscape photos counted only in the later "Rejected by the image validator" table |
| 2 | Update report lists **5** duplicates | **4** photographs are redundant duplicates; the fifth (8.48.14 PM) is a byte-identical copy of 8.48.13 PM (2), which the matching report counts separately as the only exact duplicate |
| 3 | Matching report lists **3** books "not found in production" | Only **1** truly is: `QUANTITY SURVEYING CIVIL` (no catalogue row). The other two — `PRINCIPLES OF LINEAR SYSTEMS AND SIGNALS 2ND ED` (9780198062271) and `FUNDAMENTALS OF DATABASE SYSTEMS 7TH ED` (9789673498413) — **are in the catalogue**; the matcher missed them |
| 4 | Matching report calls all 5 ambiguous pairs unresolvable | **4 of the 5** carry the distinguishing facts in their own OCR text (edition number, part number, Malaysia imprint) |
| 5 | Update report says 37 manual-review records were authorised | True, but the **9 withheld** ones are wrong-book proposals, so authorisation could not make them applicable; they are outstanding, not complete |

Totals after correction: 98 = 73 applied + 4 duplicates + 9 wrong-book + 4 rejected
+ 5 ambiguous + 3 not-found. The 3 not-found splits into 1 genuinely absent book
plus 2 matcher false negatives, which are listed with their correct records above.

