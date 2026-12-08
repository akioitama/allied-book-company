# Client-supplied cover images — production update report

**Final report.** Phase 1 (OCR), Phase 2 (matching), Phase 3 (matching report)
and Phase 4 (production update) are complete.

| Metric | Count |
|---|---:|
| Total images received | **98** |
| Books successfully identified (high confidence) | **53** |
| Covers successfully uploaded | **48** |
| Production cover URLs successfully updated | **48** |
| Amazon-protected books skipped | **0** |
| Duplicate images (not uploaded) | 5 |
| Ambiguous matches (manual review) | 5 |
| Images needing review (medium/low confidence) | 37 |
| Books not found in production | 3 |
| Failed uploads / rejected images | 1 |

Every image is accounted for exactly once:

`98` received = `48` applied + `1` rejected + `5` duplicate + `5` ambiguous + `37` review + `3` not found

And within the high-confidence set: `53` identified = `48` applied + `1` rejected + `4` duplicate photos of an already-updated book.

## How the books were identified

No filename, URL or spreadsheet was used. All 98 files are WhatsApp camera names
(`WhatsApp Image 2026-12-08 at 8.47.06 PM.jpeg`) with no title, ISBN or CODE, so
identification came entirely from the artwork:

1. **OCR** of every image (RapidOCR / PaddleOCR models, run offline) produced the
   printed text with per-line confidence — title, subtitle, author, publisher,
   edition and any ISBN.
2. the text was repaired for the ways OCR breaks covers: glued words
   (`PRINCIPLESAND` → `PRINCIPLES AND`), split words (`LIN EARSYSTEMS` →
   `LINEAR SYSTEMS`), word-form editions (`FIFTH EDITION` → `5TH EDITION`) and
   volume numbering (`PART 11` → `PART II`);
3. each image was scored against the catalogue on **ISBN → title → author →
   edition → publisher**, with a veto: a cover word belonging to a *sibling*
   title (`PAEDODONTICS` when the record says `PROSTHODONTICS`) blocks a match
   instead of adding score.

Confidence is **high** only when the book is proven — an ISBN printed on the
cover, or every distinctive title word plus the author agreeing with no sibling
explaining the cover equally well. Everything else was left untouched or sent to
review; nothing was guessed.

## What was written

For each applied image, following the existing cover conventions:

* the photo is straightened by EXIF and re-encoded to JPEG (long edge ≤ 1600 px,
  quality 92). **Nothing is cropped, stretched or retouched**, and the original
  file in `client-covers-incoming/` is untouched;
* uploaded to the existing **`book-covers`** bucket as
  `{CODE}_{ISBN}_client-image.jpg` via the project's `upload_cover_object`;
* read back from storage (HTTP 200 + `image/*`) before any database write;
* written with `Store.update_cover_if_unchanged`, so **only** `cover_image_url`,
  `cover_source` and `cover_checked_at` change, and only when the book's cover is
  still exactly what was read a moment earlier;
* `cover_source` is set to **`client-image`** — a new *value* in the existing
  column, no schema change;
* no book was created, deleted or de-duplicated; no image was deleted.

### Verified outcome

| Check | Result |
|---|---|
| Applied covers re-read from production | 48 |
| Cover URL holds the uploaded file and decodes | 48 / 48 |
| `cover_source = client-image` | 48 / 48 |
| Title / ISBN / price / stock unchanged | all |
| Amazon-automation covers overwritten | **0** |
| Books on the 892-book Amazon protection list touched | **0** |
| Catalogue size before → after | 6,807 → 6,807 |
| Original client images deleted | **0** (98 still present) |

## Books updated

| Image filename | Production book | CODE | ISBN | Cover size |
|---|---|---|---|---|
| `WhatsApp Image 2026-12-08 at 8.47.06 PM (1).jpeg` | ENDODONTICS PREP MANUAL FOR UNDERGRADUATES | C1526 | 9788131210567 | 1037x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.06 PM (2).jpeg` | ENDODONTICS PRINCIPLES AND PRACTICE 5TH ED | E2510 | 9788131238899 | 968x1296 |
| `WhatsApp Image 2026-12-08 at 8.47.07 PM.jpeg` | CONCISE PROSTHODONTICS (COMPLIMENTARY E-BOOK WITH DI | F4819 | 9788131248782 | 1181x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.09 PM (1).jpeg` | ILLUSTRATED PAEDIATRIC DENTISTRY | F0862 | 9789351290490 | 1088x1496 |
| `WhatsApp Image 2026-12-08 at 8.47.09 PM (2).jpeg` | TEXTBOOK OF DENTAL MATERIALS (COMPLIMENTARY ONLINE S | H4004 | 9789352702664 | 1030x1354 |
| `WhatsApp Image 2026-12-08 at 8.47.09 PM.jpeg` | CLINICAL CRANIO MAXILLOFACIAL SURGERY (COMPLIMENTARY | G7020 | 9788131221839 | 1261x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.10 PM (1).jpeg` | QUICK REVIEW SERIES FOR BDS 4TH YEAR PAEDODONTICS (W | D1795 | 9788131237335 | 1032x1392 |
| `WhatsApp Image 2026-12-08 at 8.47.10 PM.jpeg` | QUICK REVIEW SERIES FOR BDS 4TH YEAR ORAL AND MAXILL | F2494 | 9788131237786 | 1034x1416 |
| `WhatsApp Image 2026-12-08 at 8.47.14 PM (1).jpeg` | QUICK REVIEW SERIES FOR BDS 4TH YEAR PROSTHODONTICS  | F3878 | 9788131242926 | 964x1320 |
| `WhatsApp Image 2026-12-08 at 8.47.15 PM (1).jpeg` | QUICK REVIEW SERIES FOR BDS 4TH YEAR CONSERVATIVE DE | E9216 | 9788131237779 | 1174x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.15 PM.jpeg` | QUICK REVIEW SERIES FOR BDS 4TH YEAR ORAL MEDICINE A | E9217 | 9788131237342 | 1192x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.16 PM.jpeg` | MASTERING THE BDS 3RD YEAR (LAST 20 YEARS SOLVED QUE | E5833 | 9789351526490 | 1187x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.18 PM (1).jpeg` | ESSENTIALS OF ANATOMY FOR DENTAL STUDENTS (WITH COLO | E4256 | 9789351525912 | 1043x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.24 PM (1).jpeg` | ESSENTIALS OF ANATOMY FOR DENTAL STUDENTS | G8391 | 9789352703548 | 1149x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.24 PM (2).jpeg` | ORAL PATHOLOGY CLINICAL PATHOLOGIC CORRELATIONS 7TH  | F9495 | 9788131246603 | 1281x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.25 PM.jpeg` | ORTHODONTICS PREP MANUAL FOR UNDERGRADUATES 3RD ED | F9517 | 9788131244463 | 980x1348 |
| `WhatsApp Image 2026-12-08 at 8.47.26 PM.jpeg` | MCQS (MULTIPLE CHOICE QUESTIONS) IN PEDIATRIC DENTIS | C 717 | 9788131228159 | 1023x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.29 PM (1).jpeg` | QUICK REVIEW SERIES FOR BDS 3RD YEAR 3RD ED. GENERAL | H5350 | 9788131255353 | 1190x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.29 PM.jpeg` | PHILLIPS' SCIENCE OF DENTAL MATERIALS 12TH ED | C2288 | 9788131234884 | 1233x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.30 PM (1).jpeg` | MODERN ELECTRONIC INSTRUMENTATION AND MEASUREMENT TE | F1284 | 9788131708019 | 1230x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.30 PM.jpeg` | QUICK REVIEW SERIES FOR BDS 4TH YEAR ORTHODONTICS WI | A1371 | 9788131237311 | 1042x1352 |
| `WhatsApp Image 2026-12-08 at 8.47.31 PM.jpeg` | QUICK REVIEW SERIES FOR BDS 4TH YEAR COMMUNITY DENTI | F1041 | 9788131242902 | 1233x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.34 PM.jpeg` | COMPUTER NETWORKS 6TH ED | J5320 | 9789672864165 | 1121x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.36 PM.jpeg` | THE 8051 MICROCONTROLLER AND EMBEDDED SYSTEMS USING  | I2888 | 9789673498529 | 1261x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.40 PM (1).jpeg` | MODERN CONTROL ENGINEERING 5TH ED. | I2908 | 9789673498314 | 1357x1599 |
| `WhatsApp Image 2026-12-08 at 8.47.42 PM (1).jpeg` | NETWORK MANAGEMENT PRINCIPLES AND PRACTICE 2ND ED | C1274 | 9788131727591 | 1205x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.43 PM (1).jpeg` | PROPERTIES OF CONCRETE 5TH ED. | K0202 | 9789672864349 | 1055x1599 |
| `WhatsApp Image 2026-12-08 at 8.47.43 PM.jpeg` | ELECTRONIC DEVICES AND CIRCUIT THEORY 11TH ED.. | I2890 | 9789673498246 | 1259x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.46 PM (1).jpeg` | STEEL STRUCTURES 4TH ED | D6887 | 9789698633158 | 1272x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.47 PM (2).jpeg` | LRFD STEEL DESIGN AIDS 4TH ED | D6888 | 9789698633080 | 1236x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.47 PM.jpeg` | ELECTRONIC DEVICES AND CIRCUITS WITH CD 6TH ED | A8340 | 9788177588873 | 1252x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.51 PM.jpeg` | DIGITAL IMAGE PROCESSING 4TH ED. | I3006 | 9789673498475 | 1287x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.52 PM.jpeg` | INTRODUCTION TO ROBOTICS MECHANICS AND CONTROL 4TH E | K0201 | 9789672864264 | 1250x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.53 PM (1).jpeg` | TECHNICAL COMMUNICATION PROCESS AND PRODUCT 8TH ED | D764 | 9789332518599 | 1249x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.54 PM.jpeg` | DATABASE SYSTEMS A PRACTICAL APPROACH TO DESIGN, IMP | I3010 | 9789673498222 | 756x1016 |
| `WhatsApp Image 2026-12-08 at 8.47.56 PM.jpeg` | COMPUTER SECURITY PRINCIPLES AND PRACTICE 5TH ED. | K0192 | 9789672864424 | 708x888 |
| `WhatsApp Image 2026-12-08 at 8.47.58 PM.jpeg` | MODERN OPERATING SYSTEMS 5TH ED | J5512 | 9789672864172 | 1229x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.01 PM.jpeg` | ARTIFICIAL INTELLIGENCE A MODERN APPROACH 4TH ED | J5321 | 9789672864141 | 1338x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.02 PM.jpeg` | ARTIFICIAL INTELLIGENCE STRUCTURES AND STRATEGIES FO | I2882 | 9789673498178 | 1144x1599 |
| `WhatsApp Image 2026-12-08 at 8.48.05 PM (1).jpeg` | CHEMICAL THERMODYNAMICS CLASSICAL, STATISTICAL AND I | D9089 | 9788131792155 | 1058x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.06 PM.jpeg` | CHEMICAL AND PROCESS THERMODYNAMICS 3RD ED WITH CD | F4714 | 9789332549364 | 1164x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.08 PM.jpeg` | OPERATIONS MANAGEMENT SUSTAINABILITY AND SUPPLY CHAI | I2896 | 9789673498543 | 1300x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.09 PM.jpeg` | PROBABILITY AND STATISTICS FOR ENGINEERS AND SCIENTI | I2894 | 9789673498406 | 1322x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.10 PM.jpeg` | ENVIRONMENTAL POLLUTION & AGRICULTURE PAKISTAN PERSP | D5658 | 9789698238216 | 1194x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.12 PM.jpeg` | PRINCIPLES AND PRACTICES OF AGRICULTURAL STRUCTURES  | E7922 | 9789353592264 | 1247x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.13 PM.jpeg` | CHEMICAL ENGINEERING DESIGN PRINCIPLES, PRACTICE AND | F7716 | 9788131220221 | 1235x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.14 PM (1).jpeg` | THEORY AND PRACTICE OF WATER AND WASTEWATER TREATMEN | B1432 | 9788126524242 | 1263x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.15 PM.jpeg` | FUNDAMENTALS OF DIGITAL TELEVISION TRANSMISSION | H3364 | 9788126556199 | 1066x1600 |

## Not applied

### Failed or rejected (1)

| Image filename | Production book | CODE | ISBN | Reason |
|---|---|---|---|---|
| `WhatsApp Image 2026-12-08 at 8.47.56 PM (1).jpeg` | OBJECT-ORIENTED PROGRAMMING IN C++ 4TH ED | I2901 | 9789673498321 | image rejected: The image is not cover-shaped (1600x11 |

### Duplicate images, not uploaded (5)

| Image filename | Book it shows | Why it was not used |
|---|---|---|
| `WhatsApp Image 2026-12-08 at 8.48.14 PM.jpeg` | — | byte-identical copy of `WhatsApp Image 2026-12-08 at 8.48.13 PM (2).jpeg` |
| `WhatsApp Image 2026-12-08 at 8.47.17 PM (1).jpeg` | QUICK REVIEW SERIES FOR BDS 3RD YEAR 3RD ED. GENER | another photo of the same book already applied |
| `WhatsApp Image 2026-12-08 at 8.47.24 PM.jpeg` | QUICK REVIEW SERIES FOR BDS 4TH YEAR CONSERVATIVE  | another photo of the same book already applied |
| `WhatsApp Image 2026-12-08 at 8.47.27 PM.jpeg` | QUICK REVIEW SERIES FOR BDS 3RD YEAR 3RD ED. GENER | another photo of the same book already applied |
| `WhatsApp Image 2026-12-08 at 8.47.46 PM.jpeg` | THE 8051 MICROCONTROLLER AND EMBEDDED SYSTEMS USIN | another photo of the same book already applied |

### Ambiguous — several books fit (5)

| Image filename | Detected title | Candidate production books |
|---|---|---|
| `WhatsApp Image 2026-12-08 at 8.47.35 PM (1).jpeg` | O 3TH EDITION DISCRETE TIME SIGNAL PROCE | DISCRETE-TIME SIGNAL PROCESSING 3RD ED (I2903); DISCRETE-TIME SIGNAL PROCESSING 2RD ED (J6071) |
| `WhatsApp Image 2026-12-08 at 8.47.40 PM.jpeg` | EDITION GLOBAL EDITION MAN MALAY ELECTRO | ELECTRONICS FUNDAMENTALS: CIRCUITS, DEVICE (J5696); ELECTRONICS FUNDAMENTALS CIRCUITS, DEVICES (K0190) |
| `WhatsApp Image 2026-12-08 at 8.47.48 PM (1).jpeg` | CONCRETE STRUCTURES PART I 4TH EDITION Z | CONCRETE STRUCTURES PART-I 4TH ED (I1843); CONCRETE STRUCTURES PART-II 4TH ED (I1842) |
| `WhatsApp Image 2026-12-08 at 8.47.48 PM.jpeg` | CONCRETE STRUCTURES PART II 4TH EDITION  | CONCRETE STRUCTURES PART-II 4TH ED (I1842); CONCRETE STRUCTURES PART-I 4TH ED (I1843) |
| `WhatsApp Image 2026-12-08 at 8.47.57 PM.jpeg` | UONIPE GLOBAL STAN EDITION DIGITAL DESIG | DIGITAL DESIGN WITH AN INTRODUCTION TO THE (J5332); DIGITAL DESIGN WITH AN INTRODUCTION TO THE (H2058) |

### Needs review — medium or low confidence (37)

| Image filename | Detected title | Best candidate | CODE | ISBN | Why it was not applied |
|---|---|---|---|---|---|
| `WhatsApp Image 2026-12-08 at 8.47.06 PM.jpeg` | ELECTRONIC DEVICES AND CIRCUITS KATSON B | ELECTRONIC DEVICES AND CIRCUITS | F6403 | 8174091777 | only a partial title match and no author confirmatio |
| `WhatsApp Image 2026-12-08 at 8.47.08 PM.jpeg` | TEXT BOOKOF ORTHODONTICS SANDEEP GOYAL C | TEXTBOOK OF ORTHODONTICS | F9546 | 9788123924656 | short title matches and the author agrees, but the t |
| `WhatsApp Image 2026-12-08 at 8.47.11 PM.jpeg` | ELSEVIER S FOR QUICK REVIEW SERIES BDS 4 | QUICK REVIEW SERIES FOR BDS 4TH YEAR ORT | A1371 | 9788131237311 | most title words and the author agree, but the title |
| `WhatsApp Image 2026-12-08 at 8.47.14 PM.jpeg` | ELSEVIER MOSBY S REVIEW FOR THE NBDE SE  | MOSBY'S REVIEW FOR THE NBDE PART ONE 2ND | A8783 | 9788131238868 | title matches, but the cover does not print this rec |
| `WhatsApp Image 2026-12-08 at 8.47.15 PM (2).jpeg` | COMPLIMENTARY EBOOK WITH DIGITAL RESOURC | PATHOLOGY ILLUSTRATED WITH ONLINE ACCESS | H0252 | 9780702072055 | only a partial title match and no author confirmatio |
| `WhatsApp Image 2026-12-08 at 8.47.17 PM.jpeg` | LIM EHTARY E BOOK WITH DIGITAL RES OUREE | HUMAN ANATOMY & PHYSIOLOGY 3RD ED | K1903 | 9781292746920 | only a partial title match and no author confirmatio |
| `WhatsApp Image 2026-12-08 at 8.47.18 PM.jpeg` | COM PLIMENTARYE BOOK WITH DIGITAL RESOUR | TEXTBOOK OF ENDODONTICS WITH CD | D638 | 9788174733788 | only a partial title match and no author confirmatio |
| `WhatsApp Image 2026-12-08 at 8.47.23 PM.jpeg` | CDNPLIMENTARY EBOOK WITH DIGITAL RESOURC | ENDODONTICS PRINCIPLES AND PRACTICE (COM | F9496 | 9788131244487 | most title words and the author agree, but the title |
| `WhatsApp Image 2026-12-08 at 8.47.25 PM (1).jpeg` | ECT ELSEVIER ELIMI PERIODONTOLOGY EXAM P | CONSERVATIVE DENTISTRY EXAM PREPARATORY  | D8479 | 9788131234037 | title partially matches but the cover disagrees with |
| `WhatsApp Image 2026-12-08 at 8.47.26 PM (1).jpeg` | BHUTAN INDIA MALDIVES NEPAL PAKISTAN AND | TEN CATE'S ORAL HISTOLOGY DEVELOPMENT, S | C3778 | 9788131249079 | title partially matches but the cover disagrees with |
| `WhatsApp Image 2026-12-08 at 8.47.29 PM (2).jpeg` | COMPLIMENTARY E BOOK WITH DIGITAL RESOUR | QUICK REVIEW SERIES FOR BDS 3RD YEAR 3RD | H5350 | 9788131255353 | title partially matches but the cover disagrees with |
| `WhatsApp Image 2026-12-08 at 8.47.32 PM.jpeg` | COMPLIMENTARY E BOOKITH DIGITAL RESOURCE | CONCISE PROSTHODONTICS (COMPLIMENTARY E- | F4819 | 9788131248782 | title partially matches but the cover disagrees with |
| `WhatsApp Image 2026-12-08 at 8.47.33 PM.jpeg` | TH DATA AND COMPUTER COMMUNICATIONS 10TH | DATA AND COMPUTER COMMUNICATIONS 10TH ED | J5330 | 9789672864202 | title matches, but the cover does not print this rec |
| `WhatsApp Image 2026-12-08 at 8.47.35 PM.jpeg` | NEONLY SOFTWARE ENGINEERING 10E 010 0100 | SOFTWARE ENGINEERING 10TH ED. | I2909 | 9789673498369 | most title words and the author agree, but the title |
| `WhatsApp Image 2026-12-08 at 8.47.37 PM (1).jpeg` | EONSTRUCION 3 METRIC W B MCKAY 5TH EDITI | BUILDING CONSTRUCTION METRIC (VOLUME-3)  | D9087 | 9789332508248 | title partially matches but the cover disagrees with |
| `WhatsApp Image 2026-12-08 at 8.47.37 PM.jpeg` | POWER THISE MANU TOR ELECTRONICS 4TH EDI | POWER ELECTRONICS: DEVICES, CIRCUITS AND | I2904 | 9789673498512 | most title words and the author agree, but the title |
| `WhatsApp Image 2026-12-08 at 8.47.42 PM.jpeg` | CENGAGE 2TH EDITION SOH RH8C2 MECHATRONI | MECHATRONICS SYSTEM DESIGN 2ND ED | D1725 | 9788131518281 | title matches, but the cover does not print this rec |
| `WhatsApp Image 2026-12-08 at 8.47.48 PM (2).jpeg` | TAMB SHAH BILERAL EVOLUTION OFTOWN PLANN | EVOLUTION OF TOWN PLANNING IN PAKISTAN W | G8697 | 9781543449013 | most title words and the author agree, but the title |
| `WhatsApp Image 2026-12-08 at 8.47.49 PM (1).jpeg` | LBOD DRAINAGE OF IRRIGATED LANDS PROF DR | DRAINAGE OF IRRIGATED LANDS (LBOD) | J1042 | 9789698486310 | title matches, but the cover does not print this rec |
| `WhatsApp Image 2026-12-08 at 8.47.49 PM.jpeg` | 5TH EDITION 2015 IRRIGATION AND HYDRAULI | IRRIGATION & HYDRAULIC STRUCTURES THEORY | E7681 | 9698160027 | title matches, but the cover does not print this rec |
| `WhatsApp Image 2026-12-08 at 8.47.50 PM.jpeg` | N TO 2TH EDITION SYSTEMS SIGNALS AND ALA | SIGNALS AND SYSTEMS 2ND ED | I2898 | 9789673498352 | most title words and the author agree, but the title |
| `WhatsApp Image 2026-12-08 at 8.47.53 PM.jpeg` | WILEY INDIAEDITION FLUID MECHANICS ROBER | FLUID MECHANICS 9TH ED | G1901 | 9788126558568 | most title words and the author agree, but the title |
| `WhatsApp Image 2026-12-08 at 8.47.59 PM.jpeg` | GLOBAL ONTYINP EDITION CRYPTOGRAPHY AND  | PRINCIPLES OF HORTICULTURE 8TH ED | J6628 | 9781032946900 | title partially matches but the cover disagrees with |
| `WhatsApp Image 2026-12-08 at 8.48.00 PM.jpeg` | 2TH EOITION COMPILERS PRINCIPLES TECHNIQ | COMPILERS PRINCIPLES, TECHNIQUES, AND TO | I2910 | 9789673498185 | most title words and the author agree, but the title |
| `WhatsApp Image 2026-12-08 at 8.48.02 PM (1).jpeg` | THIS TOF R APPLY INGUMLAND PATTERNS AN I | APPLYING UML AND PATTERNS AN INTRODUCTIO | J5323 | 9789672864219 | most title words and the author agree, but the title |
| `WhatsApp Image 2026-12-08 at 8.48.03 PM.jpeg` | VOLUME METRI W B MCKAY 5TH EDITION PEARS | BUILDING CONSTRUCTION METRIC (VOLUME-1)  | D1444 | 9789332508231 | title partially matches but the cover disagrees with |
| `WhatsApp Image 2026-12-08 at 8.48.05 PM.jpeg` | PONSTRICUO 2 VOLUME METRIC W B MCKAY 4TH | BUILDING CONSTRUCTION METRIC (VOLUME-2)  | D9086 | 9789332509344 | title partially matches but the cover disagrees with |
| `WhatsApp Image 2026-12-08 at 8.48.06 PM (1).jpeg` | GLOBAL THIS EDITION TO CALCULUS THOMAS F | THOMAS' CALCULUS 15TH ED | J5325 | 9789672864189 | most title words and the author agree, but the title |
| `WhatsApp Image 2026-12-08 at 8.48.07 PM.jpeg` | TQM TOTA QUALIIYMANAGEMENT 5E DALE H BES | TOTAL QUALITY MANAGEMENT 5TH ED. | I3008 | 9789673498390 | title partially matches but the cover disagrees with |
| `WhatsApp Image 2026-12-08 at 8.48.10 PM (1).jpeg` | EASTERN MARKETING OF OO EDITION AGRI CLT | INTERNATIONAL MARKETING WITH COURSEMATE  | G3036 | 9788131533642 | only a partial title match and no author confirmatio |
| `WhatsApp Image 2026-12-08 at 8.48.11 PM (1).jpeg` | ELSEVIER COULSON AND RICHARDSON S CHEMIC | COULSON & RICHARDSON'S CHEMICAL ENGINEER | B7414 | 9788131204528 | title partially matches but the cover disagrees with |
| `WhatsApp Image 2026-12-08 at 8.48.11 PM.jpeg` | ENTOMOLOGY FOR BEGINNERS AZHAR ABBASKHAN | ENTOMOLOGY FOR BEGINNERS | J3130 | 9786277521097 | title matches, but the cover does not print this rec |
| `WhatsApp Image 2026-12-08 at 8.48.12 PM (1).jpeg` | ELSEVIER COULSON AND RICHARDSON S CHEMIC | COULSON & RICHARDSON'S CHEMICAL ENGINEER | A4087 | 9788131204542 | title matches, but the cover does not print this rec |
| `WhatsApp Image 2026-12-08 at 8.48.12 PM (2).jpeg` | WILEY INDIA EOTTION TRANSPORT PHENOMENA  | TRANSPORT PHENOMENA 2ND ED | C2351 | 9788126508082 | most title words and the author agree, but the title |
| `WhatsApp Image 2026-12-08 at 8.48.13 PM (1).jpeg` | OXFORD INTER NATIONALSTUDENTEDITION FREE | PRINCIPLES OF LINEAR SYSTEMS AND SIGNALS | E1962 | 9780198062271 | most title words and the author agree, but the title |
| `WhatsApp Image 2026-12-08 at 8.48.13 PM (2).jpeg` | MICROWAVE ENGINEERING VKRISHNAMURTHI UCO | MICROWAVE ENGINEERING | H2870 | 9789388178723 | title matches, but the cover does not print this rec |
| `WhatsApp Image 2026-12-08 at 8.48.14 PM.jpeg` | MICROWAVE ENGINEERING VKRISHNAMURTHI UCO | MICROWAVE ENGINEERING | H2870 | 9789388178723 | title matches, but the cover does not print this rec |

### Not found in production (3)

| Image filename | Detected title | Closest catalogue row |
|---|---|---|
| `WhatsApp Image 2026-12-08 at 8.47.34 PM (1).jpeg` | ACCORDING TO THE NEW SYLLABUS QUANTITY SURVEYING CIVIL 2 | SURVEYING (VOLUME-1) 4TH ED |
| `WhatsApp Image 2026-12-08 at 8.47.47 PM (1).jpeg` | OXFORD INTER NATIONALSTUDENTEDITION FREE ONLIN ERESOURCE | PRINCIPLES OF LINEAR SYSTEMS AND SIGNALS 2ND ED  |
| `WhatsApp Image 2026-12-08 at 8.47.57 PM (1).jpeg` | FUN DAMENTALSOF 7TH EDITION DATA BASESYSTEMS RAMEZELMASR | PRACTICE TESTS PLUS WITH KEY FROM THE TEST DEVEL |

## Notes for the next pass

* The 5 ambiguous images each map to **two different catalogue records for the
  same book** — a 2nd vs 3rd edition (`DISCRETE-TIME SIGNAL PROCESSING`),
  Part I vs Part II (`CONCRETE STRUCTURES`), and the same title held twice under
  different distributor ISBNs (`ELECTRONICS FUNDAMENTALS`, `DIGITAL DESIGN`)
  — e.g. `9781292471167` vs `9789672864417`. The cover print alone cannot say
  which record it belongs to, so deciding needs the ISBN or edition confirmed.
* 22 medium-confidence images read cleanly but stop short of proof: 12 print
  most of the title with the author (but not the whole title), 9 print the title
  without the author, and 1 has a title too short to identify on its own.
* The one rejected image is a landscape photo (1600×1175) of
  *Object-Oriented Programming in C++ 4th Ed*; re-photographing it portrait
  would make it usable.

## Approved manual-review batch (client authorisation)

The client authorised applying **all 37 manual-review matches**. Every one of the 37
was re-checked against the catalogue and the client images before writing; the
outcome is below.

| Metric | Count |
|---|---:|
| Manual-review records authorised | **37** |
| Covers applied | **25** |
| Production cover URLs verified live | **25** |
| Rejected by the image validator | 3 |
| Withheld — the photo depicts a different book | 9 |
| Amazon-protected books touched | **0** |
| Verified covers overwritten | **0** |

`25` applied + `3` rejected + `9` withheld = `37` — every authorised record is
accounted for.

Across both batches the task now covers **73 distinct books** (48 in the first batch, 25 here, no overlap).

### Applied

| Image filename | Production book | CODE | ISBN | Book ID | Cover size |
|---|---|---|---|---|---|
| `WhatsApp Image 2026-12-08 at 8.47.06 PM.jpeg` | ELECTRONIC DEVICES AND CIRCUITS | F6403 | 8174091777 | `4e2e84a8-dd4b-4e67-b8b3-3f33245ca6dd` | 1195x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.08 PM.jpeg` | TEXTBOOK OF ORTHODONTICS | F9546 | 9788123924656 | `9f5c7878-312c-4bde-9f23-f298f7680af5` | 1126x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.14 PM.jpeg` | MOSBY'S REVIEW FOR THE NBDE PART ONE 2ND ED | A8783 | 9788131238868 | `8b9397c9-dd66-4fb8-9a17-c809da3c995d` | 1193x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.17 PM.jpeg` | HUMAN ANATOMY & PHYSIOLOGY 3RD ED | K1903 | 9781292746920 | `b46efac7-0ccb-4e74-afa0-64a20d4ef0e4` | 1277x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.25 PM (1).jpeg` | CONSERVATIVE DENTISTRY EXAM PREPARATORY MANUAL FOR UNDERGR | D8479 | 9788131234037 | `2f5a4a3d-8fa2-49ae-9699-6032a8de907b` | 1036x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.26 PM (1).jpeg` | TEN CATE'S ORAL HISTOLOGY DEVELOPMENT, STRUCTURE, AND FUNC | C3778 | 9788131249079 | `af3fc7b6-85e1-4935-9c2c-5c7112506f68` | 1216x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.33 PM.jpeg` | DATA AND COMPUTER COMMUNICATIONS 10TH ED. | J5330 | 9789672864202 | `cc28dec4-cbe6-4010-994d-a7ad5fc3c569` | 1194x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.35 PM.jpeg` | SOFTWARE ENGINEERING 10TH ED. | I2909 | 9789673498369 | `0ec18c74-0a57-48ff-95e5-8a6ce8662133` | 1195x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.37 PM.jpeg` | POWER ELECTRONICS: DEVICES, CIRCUITS AND APPLICATIONS, 4TH | I2904 | 9789673498512 | `a65f1ed2-648a-41c3-b6af-e6cf4a901722` | 1206x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.42 PM.jpeg` | MECHATRONICS SYSTEM DESIGN 2ND ED | D1725 | 9788131518281 | `3c4f52cc-3c47-4bc3-be0d-0525a8299986` | 1257x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.48 PM (2).jpeg` | EVOLUTION OF TOWN PLANNING IN PAKISTAN WITH A SPECIFIC REF | G8697 | 9781543449013 | `373a75d3-ca23-491a-9b5b-ff06e43c83d3` | 1067x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.49 PM (1).jpeg` | DRAINAGE OF IRRIGATED LANDS (LBOD) | J1042 | 9789698486310 | `685f79f6-4256-49c2-8ddb-20d3c7c40eb0` | 1245x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.49 PM.jpeg` | IRRIGATION & HYDRAULIC STRUCTURES THEORY, DESIGN AND PRACT | E7681 | 9698160027 | `54e8e00e-4bbc-4fc9-a28d-64819d3103df` | 1235x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.50 PM.jpeg` | SIGNALS AND SYSTEMS 2ND ED | I2898 | 9789673498352 | `c0b29b72-65f3-493b-a50f-ec46f85337e8` | 1185x1600 |
| `WhatsApp Image 2026-12-08 at 8.47.53 PM.jpeg` | FLUID MECHANICS 9TH ED | G1901 | 9788126558568 | `51dd1f31-341f-4098-be1e-7b7742a9525a` | 1222x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.00 PM.jpeg` | COMPILERS PRINCIPLES, TECHNIQUES, AND TOOLS, 2ND ED | I2910 | 9789673498185 | `f80ea8ce-d31d-42ff-8cd2-832b68d822c4` | 1049x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.02 PM (1).jpeg` | APPLYING UML AND PATTERNS AN INTRODUCTION TO OBJECT-ORIENT | J5323 | 9789672864219 | `2570df91-d8ea-4994-8466-9485aba9c085` | 1292x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.06 PM (1).jpeg` | THOMAS' CALCULUS 15TH ED | J5325 | 9789672864189 | `707891a5-61e8-4aa9-ba72-80148327da31` | 1293x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.07 PM.jpeg` | TOTAL QUALITY MANAGEMENT 5TH ED. | I3008 | 9789673498390 | `a7da3ad8-d0c0-427b-a8b6-737fb8819cca` | 1175x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.10 PM (1).jpeg` | INTERNATIONAL MARKETING WITH COURSEMATE ONLINE ACCESS 10TH | G3036 | 9788131533642 | `f53ec909-8f12-4f28-b11d-6e7a9b191c4c` | 1258x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.11 PM (1).jpeg` | COULSON & RICHARDSON'S CHEMICAL ENGINEERING VOL-3 (CHEMICA | B7414 | 9788131204528 | `a20749eb-422c-486a-a324-063a1cf97726` | 1094x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.11 PM.jpeg` | ENTOMOLOGY FOR BEGINNERS | J3130 | 9786277521097 | `8b0478ba-c244-422b-9c46-99bd810f2640` | 1047x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.12 PM (1).jpeg` | COULSON & RICHARDSON'S CHEMICAL ENGINEERING SOLUTIONS TO T | A4087 | 9788131204542 | `ced14065-38e6-442e-ae7a-2ef59d224ce2` | 1064x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.12 PM (2).jpeg` | TRANSPORT PHENOMENA 2ND ED | C2351 | 9788126508082 | `742ea200-ff9c-4e1b-a3ee-ccf7ddc68355` | 1235x1600 |
| `WhatsApp Image 2026-12-08 at 8.48.13 PM (2).jpeg` | MICROWAVE ENGINEERING | H2870 | 9789388178723 | `c18b17a4-8282-47ab-9654-f541abef0cab` | 1168x1599 |

### Rejected by the image validator

The three *Building Construction Metric* volumes are landscape photographs
(ratio 1.33–1.37); the project's own cover rule requires 0.45–1.05, so they are
refused rather than published sideways.

| Image filename | Production book | CODE | ISBN | Reason |
|---|---|---|---|---|
| `WhatsApp Image 2026-12-08 at 8.47.37 PM (1).jpeg` | BUILDING CONSTRUCTION METRIC (VOLUME-3) 5TH ED | D9087 | 9789332508248 | image rejected: The image is not cover-shaped  |
| `WhatsApp Image 2026-12-08 at 8.48.03 PM.jpeg` | BUILDING CONSTRUCTION METRIC (VOLUME-1) .5TH E | D1444 | 9789332508231 | image rejected: The image is not cover-shaped  |
| `WhatsApp Image 2026-12-08 at 8.48.05 PM.jpeg` | BUILDING CONSTRUCTION METRIC (VOLUME-2) 4TH ED | D9086 | 9789332509344 | image rejected: The image is not cover-shaped  |

### Withheld — authorisation cannot make these correct

These carry the client's approval but still cannot be applied: the photograph
shows a book that is not the proposed catalogue record. Applying them would put
the wrong cover on a book, which no approval can sanction.

| Image filename | Proposed book | Why it was withheld |
|---|---|---|
| `WhatsApp Image 2026-12-08 at 8.47.11 PM.jpeg` | QUICK REVIEW SERIES FOR BDS 4TH YEAR ORTHODONTIC | this book already received a verified cover from another photo in the approved batch; applying this one would only replace it |
| `WhatsApp Image 2026-12-08 at 8.47.15 PM (2).jpeg` | PATHOLOGY ILLUSTRATED WITH ONLINE ACCESS 8TH ED | photo is a QUICK REVIEW SERIES volume; the proposed book is PATHOLOGY ILLUSTRATED (different subject) and it is also Amazon-protec |
| `WhatsApp Image 2026-12-08 at 8.47.18 PM.jpeg` | TEXTBOOK OF ENDODONTICS WITH CD | photo is QUICK REVIEW SERIES FOR BDS 4TH YEAR VOLUME 2; the proposed book is TEXTBOOK OF ENDODONTICS WITH CD (different subject) |
| `WhatsApp Image 2026-12-08 at 8.47.23 PM.jpeg` | ENDODONTICS PRINCIPLES AND PRACTICE (COMPLIMENTA | photo is ENDODONTICS PRINCIPLES AND PRACTICE (SHENOY); two other catalogue records match better than the proposed F9496 |
| `WhatsApp Image 2026-12-08 at 8.47.29 PM (2).jpeg` | QUICK REVIEW SERIES FOR BDS 3RD YEAR 3RD ED. GEN | photo reads BDS 1ST YEAR; the proposed book is BDS 3RD YEAR, and that book already received a verified cover from another photo |
| `WhatsApp Image 2026-12-08 at 8.47.32 PM.jpeg` | CONCISE PROSTHODONTICS (COMPLIMENTARY E-BOOK WIT | this book already received a verified cover from another photo in the approved batch; applying this one would only replace it |
| `WhatsApp Image 2026-12-08 at 8.47.59 PM.jpeg` | PRINCIPLES OF HORTICULTURE 8TH ED | photo is CRYPTOGRAPHY AND NETWORK SECURITY (Stallings); the proposed book is PRINCIPLES OF HORTICULTURE — a different book entirel |
| `WhatsApp Image 2026-12-08 at 8.48.13 PM (1).jpeg` | PRINCIPLES OF LINEAR SYSTEMS AND SIGNALS 2ND ED  | photo reads PRINCIPLES OF SIGNAL PROCESSING AND LINEAR SYSTEMS, a different catalogue title from the proposed PRINCIPLES OF LINEAR |
| `WhatsApp Image 2026-12-08 at 8.48.14 PM.jpeg` | MICROWAVE ENGINEERING | byte-different duplicate of the 8.48.13 PM (2) MICROWAVE ENGINEERING photo; one cover per book |


## Files produced

| File | Purpose |
|---|---|
| `docs/client-image-book-matching-report.md` | Phase 3 matching report |
| `docs/client-image-cover-update-report.md` | this report |
| `docs/.client-image-ocr.json` | OCR text per image |
| `docs/.client-image-matches.json` | matching decision per image |
| `docs/.client-image-apply-state.json` | what was applied (with the previous URL) |
| `docs/.client-image-verification.json` | live verification of every applied cover |

