# Complete production cover count audit

**Question:** how many books in the Allied Book Company production catalogue have a
good, usable book cover?

**Mode:** read-only. No cover was overwritten, uploaded, re-pointed or deleted, no
import, migration or worker was started, and no file in the project was modified
(`git status` shows only new, untracked audit scripts — 0 tracked files changed).

| Field | Value |
|---|---|
| Audit script | `backend/scripts/audit_all_production_covers.py` |
| Summariser | `backend/scripts/cover_audit_report.py` |
| Raw per-book results | `docs/.cover-audit-raw.json` (6,807 records) |
| Checkpoint | `docs/.cover-audit-state.json` (resumable, saved every 100 books) |
| Catalogue read from | Supabase `books` (SELECT only) |
| Run time | 159 s for all 6,807 books (concurrency 32), vs. the previous sequential run |

> **The catalogue is not 6,772 books.** Measured live: **6,807** rows and **6,807
> distinct primary keys** (`books.id`). Every figure below is counted once per
> `id`, never per job record or per ISBN row.

---

## 1. Headline result

| Metric | Count |
|---|---:|
| **Total production books** | **6,807** |
| **Valid, accessible covers** | **6,408** |
| — of which Amazon automation covers | 892 |
| — of which Client Excel covers | 118 |
| — of which other valid covers | 5,398 |
| **Missing covers** (no URL at all) | **195** |
| **Broken URLs** | **0** |
| **Invalid images** | **204** |
| **Unverified / mismatched covers** | **5,301** |
| **Technical failures** | **0** |

**Coverage: 6,408 / 6,807 × 100 = 94.14 %**

Reconciliation: `6,408 + 195 + 0 + 204 + 0 = 6,807` ✔ — every book lands in exactly
one verdict, so nothing is double-counted and nothing is missing.

### How the source columns must be read

The Amazon and Client Excel figures are **categories of the same 6,807 books**, not
extra books. They appear in the table above *within* the valid total:

| Source category | Books | Usable | Of which confirmed | Of which unverified | Missing | Invalid |
|---|---:|---:|---:|---:|---:|---:|
| Amazon-automation (job-verified) | 892 | 892 | 889 | 3 | 0 | 0 |
| Client Excel (this task) | 118 | 118 | 117 | 1 | 0 | 0 |
| `amazon-isbn` (2026-11-09 import) | 4,411 | 4,368 | 0 | 4,368 | 0 | 43 |
| `google` | 675 | 563 | 0 | 563 | 0 | 112 |
| `openlibrary-isbn` | 109 | 101 | 101 | 0 | 0 | 8 |
| `openlibrary` | 108 | 84 | 0 | 84 | 0 | 24 |
| `generated` (drawn placeholder) | 150 | 150 | 0 | 150 | 0 | 0 |
| `internet_archive` | 4 | 3 | 0 | 3 | 1 | 0 |
| no source recorded | 340 | 129 | 0 | 129 | 194 | 17 |
| **Total** | **6,807** | **6,408** | **1,107** | **5,301** | **195** | **204** |

`892 + 118 + 5,398 = 6,408` valid books ✔

Note that `amazon-isbn` here is **not** the same thing as the Amazon *automation*: it is
the value left by the earlier 2026-11-09 bulk import. Only the 892 books with a
verified automation job record are counted as "Amazon automation covers".

---

## 2. What "valid" means here — and the one caveat

A cover is counted **valid and accessible** only when the stored URL was fetched and the
downloaded bytes passed the project's own graders, unchanged:

1. `cover_pipeline.validate_image` — real magic bytes (JPEG/PNG/WebP), not a provider
   "no cover" stub, above the minimum-real-image byte floor;
2. `cover_import.images.validate_cover` — decodes with Pillow, at least 150×200 px,
   cover-shaped (width/height 0.45–1.05), and not a flat blank tile.

So "valid" is an **image** verdict: the file downloads and is a genuine, readable,
cover-shaped picture. Accessibility was measured, not inferred from a populated column.

### Caveat — the 150 `generated` covers

All 150 `generated` covers are uniform **600×800 drawn placeholders**, not photographs of
the actual books. They are real, readable, cover-shaped images and therefore pass the
image checks, but they are not real artwork. They are included in the 6,408 because they
are valid *images*; if you want the count of **real publisher artwork**, use
**6,258** (6,408 − 150).

---

## 3. Missing covers — 195

`cover_image_url` is empty, so there is nothing to fetch. 194 have no `cover_source`
either; one (`B7240`, *Handbook of Cancer Chemotherapy 8th ed*) is labelled
`internet_archive` but carries a NULL URL — an inconsistency worth a look, though it
affects one book.

These are the books that genuinely need a cover found for them.

---

## 4. Broken URLs — 0

Every one of the 6,612 stored URLs answered **HTTP 200 with an `image/*` content type**.
There were no 404s, no empty bodies and no HTML error pages served in place of an image.

This is a real result, not a measurement gap: the audit treats 404/410/451, empty bodies
and a `text/html` response as **broken**, and would have reported them.

---

## 5. Invalid images — 204

The file downloaded fine but is not a usable cover:

| Reason | Count |
|---|---:|
| Too small (below 150×200 px) | **157** |
| Not cover-shaped (ratio outside 0.45–1.05) | **39** |
| Blank / flat tile (no artwork detected) | **8** |
| **Total** | **204** |

By source: `google` 112, `amazon-isbn` 43, `openlibrary` 24, no source recorded 17,
`openlibrary-isbn` 8.

Examples:

| CODE | Title | Reason |
|---|---|---|
| `D3819` | — (`openlibrary-isbn` source) | 89×120 px — too small |
| *(no code)* | *Silencing Kashmir* (`google` source) | 128×184 px — too small, 10.8 KB |
| *(no code)* | *Trucks and Tuks: Decorated Vehicles of South Asia* | 500×397 px, ratio 1.26 — landscape, not a cover |

These are the "present but worthless" covers: the storefront shows them, but at
thumbnail size they are a blank tile or an unreadable scan.

---

## 6. Unverified / mismatched covers — 5,301

This is the largest group, and the one that most needs care. Every one of these
**downloads and passes every image check** — they are real, readable, cover-shaped
pictures. What cannot be established *from the stored record alone* is whether the
artwork belongs to that exact book.

| Match confidence (among the 6,408 usable) | Count |
|---|---:|
| Confirmed by the record itself | **1,107** |
| Not verifiable from the record | **5,297** |
| **Contradicted** by the record (wrong book) | **4** |

### Why most are unverifiable

5,458 of the 6,612 stored files are opaque per-book names of the form
`<uuid>.jpg` — Google and Open Library covers that were re-hosted into our own
`book-covers` bucket. The file name, and therefore the URL, states nothing about which
book it is. With only `title`, `author`, `isbn` and `cover_source` on the record, there
is no second source of truth to compare the pixels against, so the audit reports them as
**unverified** rather than guessing.

This is deliberate: those covers are **not** counted as invalid, and they are **not**
counted as confirmed. They are counted as usable (their image is fine) and flagged as
unproven.

Coverage of *confirmed* matches alone: **1,107 / 6,807 = 16.26 %**.

### The 4 contradicted covers (wrong artwork)

These have a file name that states a different book than the record does — the cover on
the shelf is for another title:

| CODE | Record ISBN | What the file name says |
|---|---|---|
| `J2103` — *Creative Haven Around the World Color by Number* | 9780486846989 | `J2103_9780190907266.jpg` — a different ISBN |
| `I6648` | 963699652 | `I6648_9780963699657.jpg` — a different ISBN |
| `E9121` | 9780199400416 | `E9421_…` — a different stock CODE |
| `J4009` | 9780323874717 | `J4009_9780323874724.jpg` — a different ISBN |

These should be treated as wrong covers, not as valid ones, and are the most urgent
items to fix — they display confidently and incorrectly.

---

## 7. Technical failures — 0

Nothing was left uncheckable: no throttling, no blocks, no timeouts, no DNS failures.

This matters for reading the other numbers. A book the audit could not reach would have
been recorded as a **technical failure** and explicitly excluded from every other count —
never silently filed as invalid. Because this count is zero, all 6,612 URL-bearing books
have a genuine verdict.

---

## 8. How the audit was run (performance)

The earlier sequential audit was far too slow. This one:

* **Concurrency 32** with a fixed worker pool pulling from a queue — a flat, predictable
  load instead of 6,807 stacked tasks;
* **20 s read timeout / 10 s connect**, with HTTP keep-alive connection reuse;
* **3 attempts** with linear backoff on timeouts, network errors and 5xx/429/403 — so a
  transient block never becomes a verdict;
* **Per-URL cache** (`docs/.cover-audit-state.json` → `urls`), so no image is downloaded
  twice within or across runs;
* **Checkpoint every 100 books** to `docs/.cover-audit-state.json` (6.5 MB at full size);
  `--resume` continues from the first unfinished book and never re-fetches a settled
  verdict;
* **Live progress counters** every 200 books (processed / rate / per-verdict tallies).

Measured: **6,807 books in 159 s (42.8 books/s)**. All 6,612 URLs live on our own
storage, so the bottleneck is our bucket, not an external site.

Verified behaviours before the full run:

| Case | Result |
|---|---|
| A URL that does not exist in the bucket | `broken` (HTTP 400/404) — not a technical failure |
| An unreachable host | `technical_failure` (ConnectError) — never called invalid |
| A real 128×184 stored image | `invalid_image` — too small |
| An opaque `<uuid>.jpg` | `unverified` — no ISBN/CODE evidence, and *not* misread as a wrong book |
| `--resume` after 60 books | 0 to audit, 60 kept |

### A bug found and fixed during the audit

The first pass read `ISBN-10`s out of UUID file names (hex group `-63c6-4feb-88f2-`
looks like digits) and reported some opaque covers as *mismatches*. Those were false
"wrong book" alarms. Evidence extraction now ignores opaque file names entirely and only
accepts whole, separator-delimited tokens whose check digit is valid. The full audit was
re-run from scratch afterwards, so the numbers above reflect the corrected logic.

---

## 9. Limitations — what this audit cannot claim

1. **Pixel-level identity is not verified for 5,297 covers.** The audit proves the *image
   is good*; for opaque file names it cannot prove the image is *this book's* artwork.
   Proving that needs a second keyed source (publisher page, Google/Open Library lookup
   by ISBN, or a vision comparison) — explicitly out of scope for a read-only count.
2. **Confirmation is only as good as the URL text.** A `{CODE}_{ISBN}` that agrees with
   the record is strong evidence, but it proves what the file was *named*, not what it
   depicts. Naming has been reliable in the sample inspected, and the 4 contradicted
   cases show the check does catch real errors.
3. **"Valid" uses the project's thresholds** (≥150×200 px, 0.45–1.05). A 160×210 cover
   counts as valid even though it is not ideal on a large card.
4. **`generated` covers pass but are placeholders** — see the caveat in §2.
5. **This is a snapshot.** URLs can rot; the 0 broken figure is true as measured today.

---

## 10. What to do next (suggested, not done — this audit is read-only)

| Priority | Action | Books |
|---|---|---|
| 1 | Replace the 4 contradicted covers (wrong artwork on the shelf) | 4 |
| 2 | Source real covers for books with **no** cover | 195 |
| 3 | Re-fetch covers that failed the image checks (mostly small Google stubs) | 204 |
| 4 | Retire the 150 drawn placeholders in favour of real artwork | 150 |
| 5 | Optionally, verify the 5,297 unproven covers by ISBN against a keyed source and record the evidence | 5,297 |

## 11. Scripts added

| Script | Purpose |
|---|---|
| `backend/scripts/cover_audit_inventory.py` | read-only inventory of the catalogue's cover columns (sizes, URL shapes, hosts) |
| `backend/scripts/audit_all_production_covers.py` | the concurrent, cached, checkpointed auditor (read-only) |
| `backend/scripts/cover_audit_report.py` | turns the checkpoint into the metrics and tables above |

All three are read-only against production. No existing project file was modified.


