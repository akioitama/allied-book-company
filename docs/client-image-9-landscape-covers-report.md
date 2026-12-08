# Ten client covers requested — nine applied, one cannot be

The client confirmed the existing photographs are acceptable as they are, including
the four taken sideways, so the aspect-ratio rule was waived for this batch. Nine of
the ten books were positively identified and their covers are now live and verified.

| Result | Count |
|---|---:|
| Books requested | **10** |
| Covers uploaded and applied | **9** |
| Live verification passed | **9** |
| Not applied — no catalogue record | **1** |
| Failed uploads | **0** |

## Applied and verified

| # | Book | Catalogue title | CODE | ISBN | Photograph | Live cover | Verification |
|---:|---|---|---|---|---|---|---|
| 1 | Building Construction Metric (Volume 1), 5th Edition | BUILDING CONSTRUCTION METRIC (VOLUME-1) .5TH ED | D1444 | 9789332508231 | `WhatsApp Image 2026-12-08 at 8.48.03 PM.jpeg` | 1600x1199 | **verified** |
| 2 | Building Construction Metric (Volume 2), 4th Edition | BUILDING CONSTRUCTION METRIC (VOLUME-2) 4TH ED | D9086 | 9789332509344 | `WhatsApp Image 2026-12-08 at 8.48.05 PM.jpeg` | 1520x1136 | **verified** |
| 3 | Building Construction Metric (Volume 3), 5th Edition | BUILDING CONSTRUCTION METRIC (VOLUME-3) 5TH ED | D9087 | 9789332508248 | `WhatsApp Image 2026-12-08 at 8.47.37 PM (1).jpeg` | 1600x1172 | **verified** |
| 4 | Concrete Structures, Part II, 4th Edition | CONCRETE STRUCTURES PART-II 4TH ED | I1842 | 9789698633172 | `WhatsApp Image 2026-12-08 at 8.47.48 PM.jpeg` | 1251x1600 | **verified** |
| 5 | Concrete Structures, Part I, 4th Edition | CONCRETE STRUCTURES PART-I 4TH ED | I1843 | 9789698633165 | `WhatsApp Image 2026-12-08 at 8.47.48 PM (1).jpeg` | 1393x1599 | **verified** |
| 6 | Object-Oriented Programming in C++, 4th Edition | OBJECT-ORIENTED PROGRAMMING IN C++ 4TH ED | I2901 | 9789673498321 | `WhatsApp Image 2026-12-08 at 8.47.56 PM (1).jpeg` | 1600x1175 | **verified** |
| 7 | Discrete-Time Signal Processing, 3rd Edition | DISCRETE-TIME SIGNAL PROCESSING 3RD ED | I2903 | 9789673498239 | `WhatsApp Image 2026-12-08 at 8.47.35 PM (1).jpeg` | 1161x1600 | **verified** |
| 8 | Digital Design with Verilog/VHDL, 6th Edition | DIGITAL DESIGN WITH AN INTRODUCTION TO THE VERILOG HDL, VHDL, AND SYSTEM VERILG 6TH ED. | J5332 | 9789672864127 | `WhatsApp Image 2026-12-08 at 8.47.57 PM.jpeg` | 984x1316 | **verified** |
| 9 | Electronics Fundamentals 9th Ed (Global Edition) | ELECTRONICS FUNDAMENTALS: CIRCUITS, DEVICES & APPLICATIONS 9TH ED | J5696 | 9781292471167 | `WhatsApp Image 2026-12-08 at 8.47.40 PM.jpeg` | 1280x1600 | **verified** |

## Not applied — Quantity Surveying (Civil)

| Field | Status |
|---|---|
| Book as printed on the cover | Quantity Surveying (Civil) — for 2nd Year Civil & Architecture Technologies |
| Author printed on the cover | Engr. Muhammad Asif Sheikh |
| Catalogue record | **None — the book is not in the catalogue** |
| ISBN | Not available — not printed on the visible cover, and no record exists to supply one |
| CODE | Not available — the book has no catalogue record |
| Photograph | `WhatsApp Image 2026-12-08 at 8.47.34 PM (1).jpeg` |

**Why it was not applied.** A cover can only be attached to an existing catalogue
record. No record exists for this title, and the instructions forbid inventing an
ISBN, CODE, author or catalogue entry.

The only superficially similar records are different books:

| Existing record | Code | ISBN | Why it is not this book |
|---|---|---|---|
| SURVEYING (VOLUME-1) 4TH ED | E1703 | 9781259028991 | A different title by a different author (Duggal); the cover reads *Quantity Surveying* by Asif Sheikh |
| SURVEYING (VOLUME-2) 4TH ED | C 163 | 9781259029837 | Likewise a different title and author |
| ASIF AWAN'S CRICKET UMPIRING & SCORING | J1079 | 0331222011117 | Unrelated subject; matched only on the name "Asif" |

**What is missing.** To apply this cover we need a catalogue record for the book. That
requires the book's **ISBN** (from the back cover or copyright page) together with the
price and stock details used for new titles. We have deliberately not guessed any of
these.

## How the covers were written

* each photograph was EXIF-straightened, bounded to 1600 px on the long edge and
  re-encoded as JPEG. **The sideways photographs were kept exactly as supplied** — not
  rotated, cropped or stretched — as the client requested;
* uploaded to the existing `book-covers` bucket as `{CODE}_{ISBN}_client-image.jpg`;
* read back from storage (HTTP 200 + `image/*`) before any database write;
* written with the conditional update, so only `cover_image_url`, `cover_source` and
  `cover_checked_at` changed, and only while the book still held its previous cover;
* every book was matched by **ISBN and CODE together**, and the write was refused if
  the ISBN resolved to a different CODE;
* no Amazon-automation cover was touched (0 of 892 protected books in this batch);
* no book was created, deleted or renamed; no image was deleted.

## Production totals after this batch

| Measure | Before | After |
|---|---:|---:|
| Books with a client-image cover | 73 | **82** |
| Catalogue size | 6,807 | **6,807** (unchanged) |
| Amazon-automation covers overwritten | — | **0** |
| Original client photographs retained | 98 | **98** |

