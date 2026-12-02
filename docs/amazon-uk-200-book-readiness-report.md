# Amazon UK — 200-Book Bulk Test Readiness Report

**Date:** 2026-11-29
**Status:** ⛔ **BLOCKED**
**Scope:** Read-only investigation. No jobs started, no Amazon/Google requests, no quota consumed, no images downloaded, no records modified.

---

## ⚠️ Headline findings

1. **`amazon.co.uk` has never produced a single product page — ever.** Across *both* jobs: **0 of 4,273** UK rows in the bulk job and **0 of 186** in the mixed batch yielded an Amazon product page. `amazon.com` in the same jobs produced **3,644** and **87**.

2. **The reported "124 manual review" were not Amazon UK successes.** All 124 were resolved by **Google Books** (`match_via: google-books-isbn`; product URLs all `books.google.com`). Amazon UK failed on all 186; Google rescued 124 into review.

3. **Job `9e91d516` is not an "Amazon UK test".** It was a *mixed-source batch*: 186 UK + 88 US + 26 no-link = 300. Its 88 `amazon.com` rows behaved normally (87 matched).

4. **Two of your stated figures are incorrect** (see §1).

5. **126 rows were lost to a single 30-minute cooldown** — an operational issue, not a network fault.

---

## 1. Historical Amazon.com vs Amazon UK comparison — verified from job records

### Your figures, checked

| Claimed | Verified | Verdict |
|---|---|---|
| Amazon.com job `c7f96250` | exists, `completed`, 10,767/10,767 | ✅ |
| "891 unique books updated" | **`succeeded = 1,335`** in the job record | ❌ **incorrect — 891 is a different, earlier number** |
| "Amazon UK test job `9e91d516`" | A **mixed** 300-row batch, not UK-only | ❌ **incorrect description** |
| 186 Amazon UK records | **186** | ✅ |
| 62 HTTP 202 | **62** | ✅ |
| 124 manual review | **124** (but all via Google) | ✅ count, ❌ attribution |
| Zero database updates | **0** (`succeeded = 0`) | ✅ |

### Job `c7f96250` (amazon.com bulk) — by WEB LINK domain

| Domain | Rows | Amazon product pages | With image URL |
|---|---:|---:|---:|
| **amazon.com** | **4,699** | **3,644** ✅ | **1,361** |
| **amazon.co.uk** | **4,273** | **0** ❌ | **0** |
| (no link) | 1,780 | 0 | 0 |
| www.pearson.com | 15 | 0 | 0 |

Job counters: succeeded 1,335 · needs_review 2,332 · not_found 457 · failed 2,375 · skipped 4,268.

> **The single most important table in this report.** Even in the "successful" Amazon.com run, **every one of the 4,273 Amazon UK rows failed** to obtain an Amazon product page. The US run succeeded *because of its US links*, not despite its UK ones.

### Job `9e91d516` (mixed batch) — by domain

| Domain | Rows | Outcome | Candidate source |
|---|---:|---|---|
| **amazon.co.uk** | **186** | 124 review / 62 Not Found | **all 124 via Google**; 0 Amazon pages |
| amazon.com | 88 | 87 review / 1 review | 87 via `amazon-search` ✅ |

---

## 2. Exact failure counts and percentages (186 Amazon UK rows)

| Category | Count | % |
|---|---:|---:|
| **HTTP 202 challenge** | **62** | **33.3%** |
| **Strict-verification rejection (on Google's candidate)** | **124** | **66.7%** |
| HTTP 403 | 0 | 0% |
| HTTP 429 | 0 | 0% |
| HTTP 5xx | 0 | 0% |
| Connection timeout | 0 | 0% |
| DNS / network failure | 0 | 0% |
| Connection reset | 0 | 0% |
| Missing image URL | 186 (all) | 100% |
| Product not found / wrong edition | 0 | 0% |

**Totals = 100%.** No timeout, DNS, reset, 5xx, 403 or 429 appears anywhere in the stored data.

### 🚫 The network-error hypothesis is REJECTED

Zero rows contain `timeout`, `ConnectError`, `reset`, `5xx`, `403` or `429`. The job recorded **no transport failures at all**. Every failure has an explicit recorded cause (202 or verification).

---

## 3. HTTP 202 response analysis

The 202s were **not** intermittent or partially-successful:

| Property | Evidence |
|---|---|
| Consistent challenge responses | Every 202 row: `product_asin = NULL`, no product URL, no image |
| Not empty-body artefacts | `classify()` now maps 202 → BLOCKED regardless of body |
| Not network errors | HTTP 202 is a *successful* status; the code correctly reads it as a WAF challenge |
| Cooldown behaviour | 30-minute per-host cooldown; subsequent UK rows skipped while active |

### ⚠️ The cooldown is the real operational problem

With `AMAZON_BLOCK_COOLDOWN_MINUTES=30`, one 202 blocks **all** later UK rows for 30 minutes — yet the job kept processing them. They were recorded as Not Found with `amazon.co.uk: HTTP 202 — paused for ~22 min`.

**126 of 186 UK rows (62 explicit + 64 during cooldown) never received an isolated attempt.**

---

## 4. Regional extraction compatibility findings

### The code has ZERO regional branching

| Component | Finding |
|---|---|
| `amazon.py` (319 lines) | **0** occurrences of `uk`/`UK` |
| `http.py` | The only "uk" is a comment documenting this very issue |
| Search URL | `f"https://www.{self.domain}/s?k={quote_plus(isbn)}&i=stripbooks"` — interpolated |
| Product URL | `f"https://www.{self.domain}/dp/{asin}"` — interpolated |
| Parser (`parse_search_results`, `parse_product_page`) | **identical for both domains** |
| Image extraction | identical |
| Cooldown | **per host** (correct behaviour) |
| **Headers** | **`Accept-Language: en-US,en;q=0.9` sent to BOTH hosts** |

### The six candidate causes

| # | Hypothesis | Verdict |
|---|---|---|
| 1 | Temporary network errors / timeouts | ❌ **Rejected** — zero transport errors recorded |
| 2 | **HTTP 202 challenge/block** | ✅ **Partly — 62 explicit (33%)** |
| 3 | **Different UK product-page HTML** | ⚠️ **Cannot be tested** — no UK product page ever retrieved |
| 4 | ISBN search / product identification failure | ⚠️ **Probable** — 0 pages from 4,459 UK searches |
| 5 | Image extraction failure | ❌ **Not proven** — never reached; nothing to extract from |
| 6 | Strict verification rejection | ✅ **124 rows (67%) — but on Google's candidates, not Amazon's** |

### Most likely root cause

`amazon.co.uk` returns 202 far more aggressively to this client than `amazon.com`. One plausible contributor: the **`Accept-Language: en-US`** header sent to the UK host — an inconsistency worth testing, though it does **not** justify evasion.

**Unknown:** whether a UK product page (once fetched) parses correctly. We have **no sample** to judge.

| (no link) | 26 | 12 review / 14 Not Found | 12 via Google |


---

## 5. Required code changes, if any

**No code changes are required for correctness or safety.** Recommended only:

| Change | Need | Notes |
|---|---|---|
| `Accept-Language` should match the host (`en-GB` for `.co.uk`) | **Recommended** | Legitimate localisation, not evasion. Low risk |
| Extract selectors behind a **testable seam** for regional HTML | **Recommended** | Prevents blind parsing changes |
| Amazon UK support validation | **Cannot be validated** without a successful page fetch | — |
| Retry / pacing changes | **None proposed** — increasing rate would be evasion | — |

**Prohibited and not proposed:** proxy rotation, UA rotation, CAPTCHA solving, fingerprint spoofing.

---

## 6. Authorization and access limitations

| Constraint | Status |
|---|---|
| Amazon Conditions of Use | Prohibit scraping / data mining / systematic collection |
| Current practice | Already reads public pages for 1,361 US covers — **not new**, but not licensed |
| HTTP 202 | An explicit access-control signal. **Must not be bypassed** |
| Commercial reuse of cover images | **UNCLEAR — DO NOT AUTOMATE** |
| Amazon Creators / PA-API | Not eligible (needs 10+ qualifying sales) |

### 🛑 The decisive blocker

**`amazon.co.uk` is actively signalling that it does not want automated access** (202 challenges plus aggressive cooldown). A 200-book run would mean repeatedly hitting a host already refusing us.

**Politeness does not equal permission.** I cannot recommend proceeding without written authorisation from Amazon.

---

## 7. Proposed 200-book test design (prepared, NOT approved, NOT executed)

### Pool availability — verified

| | |
|---|---|
| Books **not** on an `amazon-isbn` cover | 1,602 |
| …replaceable (none protected) | 1,602 |
| …with a **valid** ISBN | **1,466** |
| **200-book test feasible?** | **Yes** (1,466 available) |

Cover mix: `generated` 276 · `google` 1,115 · `openlibrary` 208 · `internet_archive` 3.

⚠️ **Only 276 are placeholders.** The other 1,326 hold *real covers*. A test should draw from the 276 placeholders; including real-cover books means replacing good covers, which needs explicit approval.

### Selection rules

1. `cover_source = 'generated'` only.
2. Exclude any `amazon-isbn`.
3. Valid ISBN (checksum) — **only ~160 of 276 placeholders qualify**.
4. Dedupe by `book_id`.

> **⚠️ A 200-book placeholder-only test is not possible** — only ~160 eligible placeholders exist. Either cap at ≤160, or explicitly authorise including real-cover books.

### Design

| Element | Specification |
|---|---|
| Source | `amazon.co.uk` only, forced (not from WEB LINK) |
| Amazon cap | `amazon_request_cap = 250` |
| **Google cap** | **`google_request_cap = 0`** — no fallback, no quota consumed |
| Strict verification | Full Tier 1 (Phase 2): ISBN, title, author, publisher, edition, binding |
| Cover protection | `amazon-isbn` never overwritten; real covers untouched |
| **Safe stop** | **Abort after 5 consecutive 202s or ≥20% 202 rate** |

### Three separate activities, three separate approvals

| Activity | Does | Writes? | Approval |
|---|---|---|---|
| **A. Dry-run plan** | Selects IDs, validates ISBNs, reports eligibility | No network | Needed |
| **B. Authorised live retrieval** | Fetches UK pages, verifies, **reports only** | **Nothing** | Needed |
| **C. Database import** | Writes covers | Yes | Needed |

---

## 8. Final recommendation

# ⛔ BLOCKED

**Not "not ready" — *blocked*.** The code is fine. The blocker is that **`amazon.co.uk` has never served this client a single product page** (0 of 4,459 attempts across two jobs) and is responding with access-control challenges.

A 200-book UK test would hit a host already refusing us, at a historical **0%** success rate, and risk escalating restrictions on **`amazon.com`**, where we currently succeed 3,647 times. **The proven US pipeline should not be jeopardised.**

### Recommended instead, in order

1. **Ask Amazon** for authorised access (PA-API / Creators eligibility, or written permission). Only this removes the blocker.
2. **Test the `Accept-Language` hypothesis on ONE UK ISBN** — a single legitimate request — to see whether localisation alone changes the 202. Needs your approval.
3. **Prioritise the 276 placeholders** via sources we can legitimately use, rather than Amazon UK.
4. **Do not** run 200 UK books on the current basis.

---

## 9. Files inspected

**Database (read-only):** `amazon_isbn_jobs`, `amazon_isbn_items` (both jobs; 11,067 items), `books` (1,602 + lookups), `cover_import_quota_daily`
**Source:** `backend/app/services/cover_import/{amazon,http,runner,strict,validate,publishers,sources,targets}.py`; `backend/app/core/config.py`
**Input data:** `WEBSITE LIST 04-11-2026-Sheet1.csv` (WEB LINK domain distribution)

## 10. Files created

- **`docs/amazon-uk-200-book-readiness-report.md`** (this report)

Temporary analysis scripts (`backend/scripts/_uk_*.py`, `_domains.py`, `_regional.py`, `_pool.py`) were used and **removed**; no production files were modified.

---

**STOPPING.** No test executed. No production changes. No Amazon or Google requests made during this investigation.
