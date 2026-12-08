# Client Excel cover update — reconciled with the Amazon.com cover automation

**Task:** apply the covers supplied in the client's `allied book co new.xlsx` to the
matching production books on Allied Book Company, **without touching any book whose
cover the previous Amazon.com cover automation had already updated successfully**.

**Outcome:**

| | |
|---|---|
| Excel rows read | **1,229** |
| Covers updated in production | **118** (all re-verified live from the database and storage) |
| Books protected because the Amazon automation updated their cover | **0 of this sheet** — 892 books are on the protection list, and none of them appears in this workbook |
| Records left for review (Group C) | **1,111** |
| Amazon-automation covers overwritten | **0** |
| Other book fields changed | **0** (only `cover_image_url`, `cover_source`, `cover_checked_at`) |

Nothing was committed, pushed or deployed. The previous Amazon automation was **not**
re-run, and no background worker was started.

---

## 1. Excel summary

File: `C:\Users\LENOVO\Downloads\allied book co new.xlsx` — one sheet (`allied book`),
14 columns: `CATEGORY, SUBJECT, CODE, ISBN, AUTHOR, TITLE, BINDING, YEAR, PUBLISHERS,
CUR, LIST PRICE, CONVERSION, QTY, WEB LINK`.

| Metric | Count |
|---|---|
| Data rows | **1,229** |
| Unique ISBNs | **1,102** |
| Rows with a WEB LINK | **573** |
| Rows without a WEB LINK | **656** |
| Rows whose ISBN passes the checksum | 1,072 |
| Rows with a blank ISBN | 126 |
| Rows with an invalid ISBN | 31 |
| Duplicate ISBNs | 1 (`9788131761625`, appears twice) |
| Rows matched to a production book | **1,082** |
| Rows with no production book for their ISBN | 147 |

### What the WEB LINKs actually are

The links were inspected one by one — they are **not** all direct image URLs:

| Link type | Rows | Notes |
|---|---|---|
| Our own storefront page (`alliedbook.com/shop/…`) | **366** | a page on this very website, not an image source |
| Direct image URL | 130 | shop CDNs (`vanguardbooks.com`, `m.media-amazon.com`, `pictures.abebooks.com`, …) |
| Product page on another shop | 77 | `kitaabnow`, `daraz`, `abebooks`, `sapnaonline`, `amazon.*`, `oup.com.pk`, … |

Only the 207 image/product-page rows could ever supply a cover; 206 of them also matched
a production book with a valid ISBN and were validated individually (Step 4).

---

## 2. Amazon automation exclusions

### How the list was established

The exclusion list is **not** inferred from `books.cover_source = 'amazon-isbn'`. That
value is held by **5,331 books** and comes from *two different events*: the original
2026-11-09 import and the 2026-11-28/29 automation. Treating the value as proof would
have wrongly protected thousands of unrelated books — and, worse, could have let an
automation cover be overwritten.

The list was built from the automation's own job records (`amazon_isbn_items`, migration
008) and then checked against live production:

1. the job row must have reached **`Database Updated`** — the engine's terminal success
   state, which is only written after the image was downloaded, validated, uploaded to
   the `book-covers` bucket **and read back**;
2. the row must carry the uploaded `new_cover_url`;
3. the book must resolve to exactly one production record (`book_id`, else ISBN);
4. **live production must still hold that exact cover** (`books.cover_image_url` equals
   the item's `new_cover_url`).

### Result

| Measure | Count |
|---|---|
| Items with status `Database Updated` across all 19 jobs | **1,347** |
| …still holding that exact cover in production | **1,347** |
| …dropped (book unclear or cover since replaced) | **0** |
| **Distinct books excluded** | **892** |
| Source of every excluded item | `match_via = amazon-search`, `verification = isbn_verified` |

Contributing jobs (all Amazon):

| Job | Label | Successful items |
|---|---|---|
| `c7f96250…` | Full re-verify 2026-11-28 (amazon.com) | 1,335 |
| `9f14a1f3…` | smoke full re-verify | 5 |
| `01456bcb…` | API smoke test | 4 |
| `f5f46523…` | Catalogue cover update 2026-11-28 | 2 |
| `833e8a35…` | Cover recovery test 5 | 1 |

Rows that were merely searched, blocked (HTTP 503/202), mismatched, "Needs Manual
Review", "Not Found", "Failed" or "Skipped" were **not** counted. The 820-book
`Phase-1-Amazon-820` job contained no success at all (all 820 rows were left `Pending`
when Amazon blocked it), so it contributes nothing.

### Do any of these books appear in the client's sheet?

**No — zero overlap**, checked three independent ways:

| Key | Matched rows |
|---|---|
| `book_id` | 0 |
| ISBN-13 | 0 |
| ISBN-10 form | 0 |

This is not surprising: the 2026-11-28 run took its covers from *Amazon* for books that
Amazon actually listed, while this client sheet supplies covers from publisher and
Pakistani/Indian retailers for a different set of titles.

**Group B is therefore empty for this workbook** — there is no book that both appears in
the sheet and was successfully updated by the Amazon automation. The 892-book list is
nonetheless held as a hard block, and the apply step refuses to write to any book on it.

The full ISBN-and-title list of those 892 books, with the cover URL each received and the
job it came from, is in `docs/.amazon-cover-exclusions.json` (`confirmed`, 1,347 records).

### Safety proof after the run

| Check | Result |
|---|---|
| Amazon-automation books re-checked against live production | **1,347 records** |
| …still carrying exactly the automation's cover | **1,347** |
| …now pointing at a `_client` cover | **0** |
| Books changed by this task that were Amazon-excluded | **0** |

---

## 3. Production updates

### Validation performed for every candidate link (Step 4)

1. the link was opened and classified as a direct image or a product page;
2. for a product page, the cover was located from the page's own data (JSON-LD
   `image`, `og:image`/`twitter:image`) or, failing that, from its `<img>` markup,
   preferring portrait-shaped artwork and refusing site chrome (footers, logos,
   banners);
3. the image was downloaded and validated with the project's own
   `cover_import.images.validate_cover` — real format (JPEG/PNG/WebP), at least
   150×200 px, cover-shaped (0.45–1.05), not a blank/placeholder tile;
4. **the book was proven** from the ISBN in the link or page: the filename
   (`…_9786277521080.jpg`), the JSON-LD/`og` ISBN, or an ISBN printed on the page —
   compared ISBN-10/13-aware. A page or filename that named a *different* ISBN was
   rejected as the wrong book;
5. when a page or file named another book's ISBN, or published no ISBN at all and its
   title did not agree, the row was **not** updated — it was recorded for review.

No replacement URL was ever invented. The one case where a shop publishes only a small
`-s.jpg` was checked: the larger variants return HTTP 404 and the published file is a
genuine 300×383 JPEG (59 KB).

### How covers were written

Following the existing cover-import conventions:

* uploaded to the existing **`book-covers`** bucket as `{CODE}_{ISBN}_client.jpg`, using
  the project's `upload_cover_object` (so the artwork keeps its bytes and aspect);
* the stored object was **read back** (HTTP 200 + `image/*`) before the database was touched;
* only `cover_image_url`, `cover_source` and `cover_checked_at` were written, through
  `Store.update_cover_if_unchanged`, so a cover that changed between validation and the
  write is refused rather than overwritten;
* `cover_source` is set to **`client-excel`** — a new *value* in the existing column (no
  schema change), matching how `manual` records admin-supplied artwork;
* the previous URL is kept in the run state (`docs/.client-cover-apply-state.json`) for
  rollback. **No image was deleted and no book was created.**

### Results

| Metric | Count |
|---|---|
| Group A identified (validated covers) | **119** |
| Withdrawn before the bulk write (see below) | 1 |
| Covers downloaded and re-validated at apply time | **118** |
| Covers uploaded and read back from storage | **118** |
| Production cover URLs updated | **118** |
| Failed updates | **0** |
| Skipped because the cover had changed underneath | **0** |
| Refused because the book was Amazon-excluded | **0** |

Replaced covers: 112 books had a stored cover (42 `google`, 28 `amazon-isbn` **from the
2026-11-09 import**, 16 `generated` placeholders, 10 `openlibrary`, 22 with no recorded
source) and 6 had no cover at all. **Zero** of them pointed at an automation-style
`{CODE}_{ISBN}.jpg` file, and none belongs to the 892-book list.

Image sizes ranged from 185×222 to 2045×2560 px. No write set a cover to a URL it already
had.

### Verification of the live result

Read back from production, independently of the apply step:

| Check | Result |
|---|---|
| Applied books re-read | **118** |
| `cover_image_url` still equals the applied URL | 118 / 118 |
| URL answers HTTP 200 with an image type and decodes | 118 / 118 |
| `cover_source` is `client-excel` | 118 / 118 |
| Title / author / ISBN / price / stock / format / year unchanged | 118 / 118 |
| **Verified** | **118** |

### One book withdrawn: `J3131`

`J3131` / ISBN `9786277521080` — *Harvesting Success: A Comprehensive Guide to Agronomy
Courses* (Punjab Books Company, 2024).

Its record holds **two different numbers**: `isbn = 9786277521073` and
`isbn13 = 9786277521080`. The sheet's ISBN matches the `isbn13` column and the supplier's
image filename states the same ISBN, but the record's `isbn` column names a different
number — so whether those are two printings of one edition, or two different editions,
could not be established from the supplied evidence.

The cover was applied during the pilot batch and then **reverted to its original cover**
(`cover_source` back to `generated`) with `scripts/revert_client_cover.py`. It is recorded
in **Group C** as *"cover applied then withdrawn"* and removed from the update list. A
human should confirm the edition and, if correct, re-run that single row.

---

## 4. Needs review (Group C)

Every Excel row that was **not** updated, with the reason it was not. Nothing in this
group was written to production.

| Reason | Rows | What it means |
|---|---|---|
| No WEB LINK in the sheet | **656** | 509 have a production book but the client supplied no link; the other 147 also have no production book |
| WEB LINK is our own storefront page | **366** | the link is `alliedbook.com/shop/…`, i.e. this very website — it cannot supply a new cover |
| Not found in production | **147** | no production book carries this ISBN and no book has this CODE (mostly local/Pakistani editions absent from the catalogue); all 147 also have no WEB LINK |
| Cover could not be verified against the ISBN | **47** | a real image was found, but neither it, its filename nor its page states this book's ISBN (typical of `m.media-amazon.com` image links, Amazon product pages that publish no ISBN, and retailer images with opaque filenames) |
| Broken or blocked link | **20** | HTTP 429/403/202/404 replies, connect failures, or an image link that returned HTML |
| Image rejected | **14** | the file failed the project's own image checks: 9 are wide site banners (649×45 / 650×45) served instead of artwork, 3 are undersized covers (125×200, 128×167, 128×169, 267×179), 2 are not decodable images |
| Image or page belongs to a different book | **6** | the link named another book's ISBN — e.g. `D764` (sheet `9789332518599`, image names `9789332508248`), `J5320` (Pearson artwork for `9781292374062`), `J0733`, `K1497`, `I3004`, `B9697` |
| Cover applied then withdrawn (`J3131`) | **1** | ISBN ambiguity inside the record itself (see §3) |
| Missing or invalid ISBN | **1** | the row has a link and a book but its ISBN fails the checksum |
| **Total** | **1,111** | = Group C |

### Not updated because a link was broken or blocked (20)

`amazon.co.uk`, `abebooks.com`, `readersend.com`, `jaypeedigital.com`, `ibpbooks.com`,
`india.oup.com`, `urdubook.com`, `bookstation.in`, `multilinebooks.com`, and several
`oup.com.pk` / `vanguardbooks.com` pages answered HTTP 403, 429 or 202, or could not be
reached at all. Each is recorded with its exact HTTP status and can simply be retried
later — the validator never records a blocked request as a final "no cover".

### Not updated because the cover was unverifiable (47)

By host: `vanguardbooks.com` 14, `m.media-amazon.com` 11, `www.amazon.com` 5,
`princebooks.pk` 4, `www.amazon.ca` 3, `oup.com.pk` 3, `www.amazon.in` 2, and one each
from `encrypted-tbn0.gstatic.com`, `capitalbookco.com`, `live.jeyaagency.com`,
`dlhcpuzfgwwcvqgahprm.supabase.co` (the client pasted a copy of our own stored cover) and
`www.amazon.co.uk`.

Two representative cases, to show why they were held rather than applied:

* `G7742` — `m.media-amazon.com/images/I/51YiSweeXeL._SY445_SX342_FMwebp_.jpg`: the URL
  and file carry no ISBN, so the artwork cannot be tied to this book;
* `A4512` — an `amazon.in/dp/8126919825` page that publishes no ISBN and whose title text
  did not match. Amazon's own search is out of scope for this task, so nothing was guessed.

---

## 5. Final reconciliation

Every one of the 1,229 Excel records is accounted for in exactly one group.

| Group | Meaning | Rows |
|---|---|---|
| **A** | Cover validated from the client's WEB LINK, applied to production and verified | **118** |
| **B** | Excluded — cover already updated by the Amazon.com automation | **0** |
| **C** | Needs review (see §4) | **1,111** |
| | **Total** | **1,229** |

`118 + 0 + 1,111 = 1,229` ✔ — every Excel record is accounted for, with no double
counting (each row is assigned by a single precedence order: Amazon-excluded → applied →
withdrawn → validation outcome → structural reason).

Group C, broken out exactly as it was assigned:

| Reason | Rows |
|---|---|
| No WEB LINK (509 with a book, 147 without) | 656 |
| WEB LINK is our own storefront page | 366 |
| Cover could not be verified against the ISBN | 47 |
| Broken / blocked link | 20 |
| Image rejected | 14 |
| Image or page belongs to a different book | 6 |
| Cover applied then withdrawn (`J3131`) | 1 |
| Missing or invalid ISBN | 1 |
| **Group C total** | **1,111** |

Note that Group B is 0 **for this workbook**, not because the exclusion work was skipped:
892 books are on the protection list and every one of them was checked against all 1,229
sheet rows. The protection held — it simply had nothing to block here.

### What production holds now

| Measure | Before | After |
|---|---|---|
| Books whose cover this task set (`cover_source = 'client-excel'`) | 0 | **118** (measured) |
| `books.cover_source = 'amazon-isbn'` books | 5,331 | **5,303** (the 28 replaced were 2026-11-09-import covers, not automation output) |
| Amazon-automation covers (`{CODE}_{ISBN}.jpg` written by the jobs) | 1,347 records | **1,347 records, unchanged** (re-verified) |
| Books in the catalogue | 6,807 | **6,807** (none created, none deleted) |
| Files deleted from `book-covers` | — | **0** |

---

## 6. Files, scripts and how to resume

**Report:** this file (`docs/client-excel-cover-update-report.md`)

**Scripts added** (all under `backend/scripts/`, all read-only unless `--apply` is given):

| Script | Purpose |
|---|---|
| `profile_client_excel.py` | Step 1 — reads the workbook, classifies every WEB LINK, matches ISBN → production |
| `amazon_cover_exclusions.py` | Step 2 — builds the Amazon-automation exclusion list from job items and verifies it against live covers |
| `validate_client_cover_links.py` | Steps 3–4 — fetches and validates every candidate link (resumable, checkpointed) |
| `apply_client_cover_links.py` | Step 5 — uploads, reads back and writes the cover columns; refuses Amazon-excluded books |
| `verify_client_cover_updates.py` | Step 6 — re-reads every applied cover from production and storage |
| `audit_client_cover_safety.py` | proves no Amazon-automation cover was replaced |
| `reconcile_client_cover_task.py` | assigns every Excel row to Group A / B / C |
| `build_client_cover_report.py` | produces the figures used in this report |
| `revert_client_cover.py` | withdraws one applied cover back to the one it replaced |
| `diagnose_link.py` | explains why a single link passed or failed |

**Run state** (needed to resume or roll back):

* `docs/.client-excel-profile.json` — every row, its matched book and previous cover
* `docs/.amazon-cover-exclusions.json` — the 1,347 verified automation records (892 books)
* `docs/.client-cover-plan.json` — the per-row validation decision and image evidence
* `docs/.client-cover-apply-state.json` — what was applied (with the previous URL) and reverted
* `docs/.client-cover-verification.json`, `docs/.client-cover-safety.json`,
  `docs/.client-cover-reconciliation.json` — the proof for this report

To resume, or to pick up the rows that are still open after a manual decision:

```powershell
cd backend
# retry the links that were blocked (429/403/202) — they are not final failures
.venv\Scripts\python.exe -m scripts.validate_client_cover_links --resume
# apply anything newly validated (never touches already-applied or Amazon-excluded books)
.venv\Scripts\python.exe -m scripts.apply_client_cover_links --apply --resume
# withdraw a single cover if a review decides against it
.venv\Scripts\python.exe -m scripts.revert_client_cover <CODE> --apply
```

---

## 7. Answers to the specific questions asked

| Question | Answer |
|---|---|
| Total Excel rows | 1,229 |
| Unique ISBNs | 1,102 |
| Rows with WEB LINK | 573 (366 of them point back at our own shop) |
| Rows without WEB LINK | 656 |
| Duplicate ISBNs | 1 (`9788131761625`) |
| Books matched to production | 1,082 rows |
| Books excluded because the Amazon automation updated them | **0 of this sheet** (892 books are on the protection list; none appears here) |
| Evidence for each excluded book | `amazon_isbn_items` row with status `Database Updated`, its uploaded `new_cover_url`, and live `books.cover_image_url` equal to that URL — 1,347 records, all re-verified |
| Eligible books identified | 119 validated, 118 applied (1 withdrawn) |
| Covers downloaded | 118 (plus the page and image fetches made while validating 206 links) |
| Covers uploaded | 118, each read back from storage |
| Production cover URLs updated | 118 |
| Failed updates | 0 |
| Missing links | 656 |
| Broken links | 20 |
| Unverified / incorrect covers | 47 unverifiable, 6 wrong book, 14 rejected images |
| ISBN mismatches / bad ISBNs | 1 invalid ISBN; 1 internal ISBN inconsistency (withdrawn) |
| Books not found in production | 147 |
| Amazon-automation covers overwritten | **0** |
| Book fields other than the cover changed | **0** |

---

## 8. Appendix — the 118 books updated

Each row below was downloaded from the client's link, validated, uploaded as
`{CODE}_{ISBN}_client.jpg`, read back, and then verified live in production.

| # | CODE | ISBN | Title | Cover size | Cover it replaced |
|---:|---|---|---|---|---|
| 1 | `A2716` | 9781108474399 | HIGH-RISK PREGNANCY MANAGEMENT OPTIONS (2 VOLS SET) 5TH ED | 960x1280 | our storage (per-book file) |
| 2 | `A6939` | 9789351297178 | SKEELS' HANDBOOK OF CANCER THERAPY SOUTH ASIAN 9TH ED | 740x1164 | our storage (per-book file) |
| 3 | `A8341` | 9780195479256 | LINGUISTICS FOR BEGINNERS BASIC CONCEPTS | 406x548 | our storage (per-book file) |
| 4 | `A8701` | 9780195779806 | PAKISTAN A DREAM GONE SOUR | 406x548 | our storage (per-book file) |
| 5 | `B0629` | 9694024986 | PAKISTAN BETWEEN MOSQUE AND MILITARY | 240x361 | our storage (per-book file) |
| 6 | `B3169` | 9780199066162 | POEMS FROM IQBAL RENDERIG IN ENGLISH VERSE WITH COMPARATIVE URDU TEXT | 406x548 | our storage (per-book file) |
| 7 | `B3508` | 9789350144886 | UNCONVENTIONAL MANUFACTURING PROCESSES | 268x400 | our storage (per-book file) |
| 8 | `B3632` | 9789694025575 | THE FUTURE OF PAKISTAN | 240x349 | our storage (per-book file) |
| 9 | `B4059` | 9789697342747 | THE CHARISMATIC LEADER QUAID-I-AZAM MOHAMMAD ALI JINNAH AND THE CREATI | 265x265 | our storage (per-book file) |
| 10 | `B4883` | 9789694025469 | MILITARY, CIVIL SOCIETY AND DEMOCRATIZATION IN PAKISTAN | 185x279 | our storage (per-book file) |
| 11 | `B7816` | 9788131517932 | MANAGEMENT SCIENCE MODELING 4TH ED | 234x300 | our storage (per-book file) |
| 12 | `B9020` | 9788131256770 | WHITE AND PHAROAH'S ORAL RADIOLOGY PRINCIPLES AND INTERPRETATION 2ND S | 960x1280 | our storage (per-book file) |
| 13 | `B9161` | 969402126X | THE MURDER OF HISTORY A CRITIQUE OF HISTORY TEXTBOOKS USED IN PAKISTAN | 720x1080 | our storage (per-book file) |
| 14 | `C1984` | 9789694026084 | BHUTTO A POLITICAL BIOGRAPHY | 185x278 | our storage (per-book file) |
| 15 | `C3305` | 9789699988998 | TREK TO PAKISTAN | 313x487 | our storage (per-book file) |
| 16 | `C6660` | 9780195472462 | OXFORD PRACTICE GRAMMAR WITH ANSWERS 2ND ED | 406x548 | our storage (per-book file) |
| 17 | `C7215` | 9780199408719 | INTIKHAB IBNE SAEED URDU FASANAY | 406x548 | no cover stored |
| 18 | `C9646` | 9789351291299 | PHARMACOGNOSY 9TH ED | 361x500 | our storage (per-book file) |
| 19 | `D1444` | 9789332508231 | BUILDING CONSTRUCTION METRIC (VOLUME-1) .5TH ED | 500x500 | our storage (per-book file) |
| 20 | `D2220` | 9780195774627 | JINNAH OF PAKISTAN | 406x548 | our storage (per-book file) |
| 21 | `D2699` | 9789694025612 | REFORMING THE GOVERNMENT IN PAKISTAN | 185x278 | our storage (per-book file) |
| 22 | `D4110` | 9780199064847 | WE'VE LEARNT NOTHING FROM HISTORY PAKISTAN: POLITICS AND MILITARY POWE | 406x548 | our storage (per-book file) |
| 23 | `D5218` | 9780190707842 | WAVELL AND THE DYING DAYS OF THE RAJ BRITAIN'S PENULTIMATE VICEROY IN  | 406x548 | our storage (per-book file) |
| 24 | `E1131` | 9780199068258 | WILLOUGHBY'S MINUTE TREATY OF NOWNAHAR FRAUD AND BRITISH SINDH | 406x548 | our storage (per-book file) |
| 25 | `E5833` | 9789351526490 | MASTERING THE BDS 3RD YEAR (LAST 20 YEARS SOLVED QUESTIONS) INCLUDES 2 | 320x429 | our storage (per-book file) |
| 26 | `E7140` | 9780199401833 | ISSUES IN PAKISTAN'S ECONOMY A POLITICAL ECONOMY PERSPECTIVE 3RD ED | 240x322 | our storage (per-book file) |
| 27 | `E7420` | 9789699988110 | POLITICS IN PAKISTAN THE NATURE AND DIRECTION OF CHANGE | 277x500 | our storage (per-book file) |
| 28 | `E8174` | 9780230525139 | SHERIDAN: COMEDIES A SELECTION OF CRITICAL ESSAYS | 314x500 | our storage (per-book file) |
| 29 | `E8502` | 9694023580 | STUDIES IN HISTORY AND POLITICS | 720x1080 | our storage (per-book file) |
| 30 | `E876` | 9694024919 | THE IDEA OF PAKISTAN | 720x1080 | our storage (per-book file) |
| 31 | `E9421` | 9780199400416 | PAKISTAN A NEW HISTORY, | 265x265 | our storage (per-book file) |
| 32 | `E945` | 9780190702571 | PAKISTAN'S FOREIGN POLICY 1947-2019 A CONCISE HISTORY 5TH ED | 265x265 | our storage (per-book file) |
| 33 | `F0571` | 9789698238353 | APPLIED ENTOMOLOGY A PAKISTAN PERSPECTIVE 5TH ED | 300x383 | our storage (per-book file) |
| 34 | `F4489` | 9780199068357 | A HISTORY OF PAKISTANI LITERATURE IN ENGLISH 1947-1988 | 406x548 | our storage (per-book file) |
| 35 | `F6450` | 9788122428025 | SIX SIGMA PROJECT MANAGEMENT: A POCKET GUIDE | 177x271 | no cover stored |
| 36 | `G1695` | 9789694026053 | THE PAKISTAN ANTI-HERO HISTORY OF PAKISTANI NATIONALISM THROUGH THE LI | 185x319 | our storage (per-book file) |
| 37 | `G3053` | 9780195472196 | OXFORD ENGLISH FOR UNDERGRADUATES REVISED AND UPDATED | 406x548 | no cover stored |
| 38 | `G3925` | 9789694026015 | KALA BAGH DAM SIFTING FACT FROM FICTION | 720x1080 | our storage (per-book file) |
| 39 | `G4876` | 9780199403493 | URDU POETRY, 1935-1970 THE PROGRESSIVE EPISODE | 406x548 | our storage (per-book file) |
| 40 | `G6877` | 9788175248359 | ENCYCLOPAEDIA OF SPORTS 5 VOLS SET | 1167x1767 | our storage (per-book file) |
| 41 | `G8085` | 9780199405664 | CITYSCAPES OF VIOLENCE IN KARACHI PUBLICS AND COUNTERPUBLICS | 406x548 | our storage (per-book file) |
| 42 | `H1169` | 9780199406074 | ENHANCING PRIMARY SCIENCE TEACHING THROUGH SCHOOL-BASED MENTORS A STUD | 406x548 | our storage (per-book file) |
| 43 | `H1170` | 9780199407569 | PURDAH AND POLYGAMY LIFE IN AN INDIAN MUSLIM HOUSEHOLD | 406x548 | our storage (per-book file) |
| 44 | `H1171` | 9780199407330 | FREEDOM OF THE PRESS THE WAR ON WORDS (1977-1978) | 406x548 | our storage (per-book file) |
| 45 | `H2414` | 9780143423980 | SOURCES OF INDIAN TRADITIONS MODERN INDIA. PAKISTAN. AND BANGLADESH | 407x650 | our storage (per-book file) |
| 46 | `H5106` | 9789388313766 | LANGMAN'S MEDICAL EMBRYOLOGY SOUTH ASIAN 14TH ED | 960x1280 | our storage (per-book file) |
| 47 | `H6699` | 9789697280001 | STATE AND SOCIETY IN PAKISTAN | 600x1082 | our storage (per-book file) |
| 48 | `I0984` | 9780190701840 | PUNJAB AND THE WAR OF INDEPENDENCE 1857-1858 FROM COLLABORATION TO RES | 265x265 | our storage (per-book file) |
| 49 | `I1582` | 9780190701314 | PAKISTAN ALTERNATIVE IMAGININGS OF THE NATION STATE | 265x265 | our storage (per-book file) |
| 50 | `I2517` | 9789389702637 | BOARD REVIEW SERIES GROSS ANATOMY 9TH ED (SOUTH ASIAN ED) | 960x1280 | our storage (per-book file) |
| 51 | `I2879` | 9789673498468 | APPLIED THERMODYNAMICS: FOR ENGINEERING TECHNOLOGISTS 5TH ED | 600x800 | our storage (per-book file) |
| 52 | `I2886` | 9789673498260 | HUMAN RESOURCE MANAGEMENT 15TH ED. | 960x1280 | our storage (per-book file) |
| 53 | `I2887` | 9789673498345 | PRINCIPLES OF MARKETING 17TH ED. | 1200x1200 | our storage (per-book file) |
| 54 | `I2895` | 9789673498451 | MANAGEMENT INFORMATION SYSTEMS MANAGING THE DIGITAL FIRM 16TH ED | 960x1280 | our storage (per-book file) |
| 55 | `I2897` | 9789673498383 | TOPOLOGY 2ND ED, | 1200x1200 | our storage (per-book file) |
| 56 | `I2899` | 9789673498093 | C HOW TO PROGRAM WITH AN INTRODUCTION TO C++ WITH ONLINE ACCESS 8TH ED | 960x1280 | our storage (per-book file) |
| 57 | `I2909` | 9789673498369 | SOFTWARE ENGINEERING 10TH ED. | 2045x2560 | our storage (per-book file) |
| 58 | `I2910` | 9789673498185 | COMPILERS PRINCIPLES, TECHNIQUES, AND TOOLS, 2ND ED | 1200x1200 | our storage (per-book file) |
| 59 | `I3005` | 9789673498536 | MARKETING MANAGEMENT 15TH ED. | 1200x1200 | our storage (per-book file) |
| 60 | `I3007` | 9789673498277 | INTERNATIONAL RELATIONS 11TH ED.. | 600x751 | our storage (per-book file) |
| 61 | `I3012` | 9789673498420 | CONSUMER BEHAVIOR 12TH ED. | 1200x1200 | our storage (per-book file) |
| 62 | `I5897` | 9780190704278 | ZULFI BHUTTO OF PAKISTAN HIS LIFE AND TIMES. | 265x265 | our storage (per-book file) |
| 63 | `I6416` | 9780195799248 | THE PUNJAB UNDER IMPERIALISM, 1885-1947 | 265x265 | our storage (per-book file) |
| 64 | `I6417` | 9780190706456 | LAHORE TOPOPHILIA OF SPACE AND PLACE. | 265x265 | our storage (per-book file) |
| 65 | `I6419` | 9780190707897 | EDUCATION POLICIES IN PAKISTAN POLITICS, PROJECTIONS, AND PRACTICES 2N | 265x265 | our storage (per-book file) |
| 66 | `I7767` | 9789694026411 | CIRCULAR HISTORY OF PAKISTAN | 185x278 | our storage (per-book file) |
| 67 | `I7771` | 9789694026275 | RELIGION, LAND AND POLITICS IN PAKISTAN A STUDY OF PIRI-MURIDI | 185x279 | our storage (per-book file) |
| 68 | `I7773` | 9789694026398 | PEOPLE'S ROLE IN STRUGGLE FOR PAKISTAN 1940-47 | 185x278 | our storage (per-book file) |
| 69 | `I7774` | 9789694026381 | RUTTIE JINNAH THE WOMEN WHO STOOD DEFIANT | 185x278 | our storage (per-book file) |
| 70 | `I7775` | 9789694026466 | INDIAN MUSLIMS SOCIOLOGY OF A RELIGIOUS MINORITY | 720x1080 | our storage (per-book file) |
| 71 | `I7776` | 9789694026350 | HYBRID RULE IN PAKISTAN | 185x278 | our storage (per-book file) |
| 72 | `I9987` | 9780190703943 | PRINCIPLES OF ADMINISTRATIVE LAW A COMPARATIVE STUDY 2ND ED | 406x548 | our storage (per-book file) |
| 73 | `J1006` | 9789697343768 | SOUTH ASIAN FILMSCAPES TRANREGIONAL ENCOUTERS | 406x548 | our storage (per-book file) |
| 74 | `J1012` | 9780190708825 | HISTORY, MEMORY, FICTION NEW DIMENSIONS IN CONTEMPORARY PAKISTANI AND  | 265x265 | our storage (per-book file) |
| 75 | `J1029` | 9789694026527 | PAKISTAN POLITICS/ECONOMICS/CULTURE/PEOPLE | 185x278 | our storage (per-book file) |
| 76 | `J1030` | 9789694026343 | NAWAZ SHARIF UNDER SIEGE | 720x1080 | no cover stored |
| 77 | `J1032` | 9789694026237 | PEOPLES HISTORY OF PUNJAB | 185x279 | our storage (per-book file) |
| 78 | `J1034` | 9789694026503 | LOOKING FOR THE ENEMY MULLAH OMAR AND THE UNKNOWN TALIBAN | 185x278 | no cover stored |
| 79 | `J1039` | 9789694026565 | PAKISTAN ECONOMIC CHALLENGES AND SOLUTIONS | 720x1076 | our storage (per-book file) |
| 80 | `J2063` | 9780199402052 | OUR BHITAI | 406x548 | our storage (per-book file) |
| 81 | `J2064` | 9780199067954 | OUR SHAIKH SA'DI A SLECTION FROM GULISTAN AND BUSTAN | 406x548 | our storage (per-book file) |
| 82 | `J2065` | 9780199403677 | OUR RUMI | 406x548 | our storage (per-book file) |
| 83 | `J2463` | 9789694026602 | SECULAR MUSLIM JINNAH,HIS POLITICS AND PAKISTAN | 720x1042 | our storage (per-book file) |
| 84 | `J2912` | 9789694026633 | LAHORE IN THE 21TH CENTURY THE FUNCTIONING AND DEVELOPMENT OF A MEGACI | 720x1051 | our storage (per-book file) |
| 85 | `J2913` | 9789694026626 | FALL OUT POWER,INTRIGUE AND POLITICAL UPHEAVAL IN PAKISTAN | 480x687 | our storage (per-book file) |
| 86 | `J3492` | 9789694026619 | THE JUDICIARY AND POLITICS IN PAKISTAN 1999-2013 A HISTORY OF INSTITUT | 720x1061 | our storage (per-book file) |
| 87 | `J3995` | 9780199408771 | DESTINED TO FAIL DEMOCRACY AND STATE BUILDING EXPERIMENT IN POST-TALIB | 265x265 | our storage (per-book file) |
| 88 | `J5150` | 9789694026824 | OF REASON ROMANCE AND RUIN A CONCEPTUAL HISTORY OF THE 'PAKISTAN IDEOL | 480x780 | our storage (per-book file) |
| 89 | `J5606` | 9789697347940 | LEGAL SYSTEM OF PAKISTAN | 265x265 | our storage (per-book file) |
| 90 | `J6252` | 9789697347568 | FAMILY LAWS IN PAKISTAN 2ND ED | 406x548 | our storage (per-book file) |
| 91 | `J6341` | 9789696379546 | WHEELER'S DENTAL ANATOMY, PHYSIOLOGY AND OCCLUSION 11TH ED | 640x840 | our storage (per-book file) |
| 92 | `J6946` | 9789694026831 | PAKISTAN PARTITION POLITICS AND SOCIETY | 480x767 | our storage (per-book file) |
| 93 | `J6947` | 9789694026770 | PRESS AND PARTITION OF PUNJAB CASE OF CIVIL & MILITARY GAZETTE (1946-1 | 480x707 | our storage (per-book file) |
| 94 | `J6949` | 9789694026435 | HONOUR AMONG SPIES | 185x278 | our storage (per-book file) |
| 95 | `J6950` | 9789694026848 | FISCAL FEDERALISM IN PAKISTAN | 480x698 | our storage (per-book file) |
| 96 | `J6951` | 9789694026756 | PAYING THE PRICE RELIGIOUS EXTREMISM, MISOGYNY, TRANSPHOBIA & CLASS AP | 330x568 | our storage (per-book file) |
| 97 | `J6952` | 9789694026558 | A HOUSE IN LAHORE GROWING UP JEWISH IN PAKISTAN | 720x1050 | our storage (per-book file) |
| 98 | `J6954` | 9789694026817 | IDEA OF PAKISTAN IN COLONIAL PUNJAB CRAVING AN IDEAL MUSLIM STATE | 330x533 | no cover stored |
| 99 | `J6955` | 9789694026787 | PAKISTAN HOW TO LIVE WITHIN MEANS ADDRESSING CHRONIC FISAL DEFICITS | 480x696 | our storage (per-book file) |
| 100 | `J6957` | 9789694026589 | JINNAH KI KAMYABI NAKAMI AUR TAREKH MEIN KIRDAR (URDU) | 720x957 | our storage (per-book file) |
| 101 | `J7323` | 9789694026862 | WAR COUPS & TERROR PAKISTAN'S ARMY IN YEARS OF TURMOIL | 480x756 | our storage (per-book file) |
| 102 | `J8169` | 9789697280575 | CHINA-PAKISTAN AGRICULTURAL CORRIDOR BOOSTING PAKISTAN'S AGRICULTURAL  | 185x222 | our storage (per-book file) |
| 103 | `J8709` | 9789694026800 | COMIC PERFORMANCE IN PAKISTAN THE BHAND | 480x719 | our storage (per-book file) |
| 104 | `J8711` | 9789694027036 | BANGLADESH EYEWITNESS TO SEPARATION A DIPLOMANT'S JOURNEY FROM EAST TO | 330x523 | our storage (per-book file) |
| 105 | `J8712` | 9789694027050 | WE, THE MOB: A STREAM-OF-THOUGHT EXPLORATION OF THREE POPULIST UPRISIN | 330x569 | our storage (per-book file) |
| 106 | `J8713` | 9789694026930 | DEFYING THE EMPIRE PASHTUN RESISTANCE AGAINST THE BRITISH ( 1897-14947 | 330x528 | our storage (per-book file) |
| 107 | `J8715` | 9789694027067 | THE ASSASSINATION OF LIAQUAT ALI KHAN (1947-1952) | 330x578 | our storage (per-book file) |
| 108 | `J8883` | 9789694488608 | ISLAMIC PARADIGM OF LIFE VOL 2 ISLAMIC PHILOSPHY OF LIFE | 1531x2560 | our storage (per-book file) |
| 109 | `K0683` | 9786275225836 | LANGUAGE, GENDER, AND POWER THE POLITICS OF REPRESENTATION AND HEGEMON | 960x1280 | our storage (per-book file) |
| 110 | `K0828` | 9780190704247 | COVER POINT IMPRESSIONS OF LEADERSHIP IN PAKISTAN. | 265x265 | our storage (per-book file) |
| 111 | `K0830` | 9786275226529 | SHAMEFUL FLIGHT | 406x548 | our storage (per-book file) |
| 112 | `K1291` | 9789694027135 | HISTORY OF SHAM ELECTIONS IN PAKISTAN 1971-2024 | 720x1116 | our storage (per-book file) |
| 113 | `K1292` | 9789694027142 | STATE INSECURITY AND SHADOWED ELECTIONS IN PAKISTAN 1947-1971 | 720x1114 | our storage (per-book file) |
| 114 | `K1298` | 9780195479461 | ENGLISH SKILLS FOR CLASS XI | 406x548 | our storage (per-book file) |
| 115 | `K1495` | 9789694027272 | FATIMA JINNAH THE FIRST SCHOLARLY BIOGRAPHY OF THE "NEW COLONIAL WOMAN | 550x888 | our storage (per-book file) |
| 116 | `K1496` | 9789694027081 | WAITING IN THE WINGS VOL 1 & VOL 2 COMBINED | 720x1108 | our storage (per-book file) |
| 117 | `K1499` | 9789694027180 | BIHARI MUSLIMS IN PAKISTAN A HISTORICAL STUDY | 550x888 | our storage (per-book file) |
| 118 | `K1504` | 9789694026251 | PAKISTANI TAREKH KA QATAL (URDU) | 720x1080 | our storage (per-book file) |




