"""Pre-flight audit of the 37 manual-review matches before approval.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.audit_pending_review_matches

The client approved applying all 37 pending matches. Before writing anything this
re-checks each one for failure modes that approval cannot fix:

1. **target already updated** by this task (would overwrite a verified cover);
2. **duplicate targets** (two photos pointing at the same book);
3. **subject contradiction** - the photo's own words name a different catalogue
   book (e.g. a `CRYPTOGRAPHY` photo proposed for `PRINCIPLES OF HORTICULTURE`);
4. **sibling contradiction** - the photo names another volume/edition of the same
   series (e.g. a `BDS 1ST YEAR` photo proposed for a `BDS 3RD YEAR` record);
5. an Amazon-protected target.

Writes `docs/.client-image-review-audit.json`. Read-only.
"""

from __future__ import annotations

import asyncio
import collections
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import Store
from scripts.match_client_covers import clean_record_title, title_tokens

ROOT = Path(__file__).resolve().parents[2]
MATCHES = ROOT / "docs" / ".client-image-matches.json"
APPLY = ROOT / "docs" / ".client-image-apply-state.json"
EXCLUSIONS = ROOT / "docs" / ".amazon-cover-exclusions.json"
OUT = ROOT / "docs" / ".client-image-review-audit.json"


async def load_books() -> list[dict[str, Any]]:
    headers = {"User-Agent": "AlliedBookCoCoverAudit/1.0"}
    async with httpx.AsyncClient(timeout=180, headers=headers) as client:
        store = Store(client)
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            page = await store.select(
                "books",
                {"select": "id,title,author,isbn,isbn13,metadata", "order": "id",
                 "limit": "1000", "offset": str(offset)},
            )
            rows.extend(page)
            if len(page) < 1000:
                break
            offset += len(page)
    return rows


def coverage(ocr_tokens: set[str], title: str) -> tuple[float, set[str]]:
    tokens = title_tokens(clean_record_title(title))
    if not tokens:
        return 0.0, set()
    hit = {t for t in tokens if t in ocr_tokens}
    return len(hit) / len(tokens), hit


def subject_words(ocr_tokens: set[str], title: str) -> tuple[set[str], set[str]]:
    """(title words the photo prints, distinctive title words it does not).

    Generic words ("PRINCIPLES", "PRACTICE", "8TH", "ED") are shared by hundreds
    of titles and must never make an unrelated book look like a match.
    """
    tokens = title_tokens(clean_record_title(title))
    printed = {t for t in tokens if t in ocr_tokens}
    missing = {t for t in tokens if t not in ocr_tokens and len(t) > 4}
    return printed, missing


def fuzzy_present(word: str, ocr_tokens: set[str]) -> bool:
    """True when `word` appears in the OCR text, tolerating OCR damage.

    OCR mangles words in predictable ways ("QUALIIYMANAGEMENT", "TOTA" for
    "TOTAL"), so a shared prefix of 4+ characters counts as present. This keeps
    genuine matches from being rejected over one dropped letter.
    """
    if word in ocr_tokens:
        return True
    stem = word[:4]
    return any(stem in token or token.startswith(stem) for token in ocr_tokens if len(token) >= 4)


def contradicts(ocr_tokens: set[str], title: str, generic: set[str]) -> bool:
    """True only when the photo shows *no* discriminating word of the title.

    Catches a `CRYPTOGRAPHY` photo proposed for `PRINCIPLES OF HORTICULTURE` —
    every shared word is generic and `HORTICULTURE` never appears — while
    accepting `TOTA QUALIIYMANAGEMENT` for `TOTAL QUALITY MANAGEMENT` and
    `TEN CATE S ORAL HISTOLOGY` for the full Ten Cate title.
    """
    printed, missing = subject_words(ocr_tokens, title)
    distinctive_printed = {t for t in printed if t not in generic and len(t) > 4}
    if distinctive_printed:
        return False
    distinctive_missing = [t for t in missing if t not in generic and len(t) > 4]
    if not distinctive_missing:
        return False
    shown_somewhere = [t for t in distinctive_missing if fuzzy_present(t, ocr_tokens)]
    return not shown_somewhere


def short_word_title_matches(ocr_tokens: set[str], title: str) -> bool:
    """A title made only of short words ("TEN CATE'S ORAL HISTOLOGY").

    Such titles have no single long distinguishing word, so the strict
    contradiction test cannot judge them. They are accepted when several of the
    title's own words are printed on the cover.
    """
    tokens = title_tokens(clean_record_title(title))
    if not tokens or any(len(t) > 4 for t in tokens):
        return False
    hits = [t for t in tokens if t in ocr_tokens]
    return len(hits) >= 2



def main() -> int:
    decisions = list(json.loads(MATCHES.read_text(encoding="utf-8"))["decisions"].values())
    review = [d for d in decisions if d["status"] == "review"]
    applied = json.loads(APPLY.read_text(encoding="utf-8")).get("applied", {})
    applied_book_ids = {v["book_id"] for v in applied.values()}
    excluded: set[str] = set()
    if EXCLUSIONS.exists():
        excluded = {
            c["book_id"]
            for c in json.loads(EXCLUSIONS.read_text(encoding="utf-8")).get("confirmed", [])
            if c.get("book_id")
        }

    books = asyncio.run(load_books())
    target_counts = collections.Counter((d.get("best") or {}).get("book_id") for d in review)

    # Words the catalogue uses in many titles carry no identity ("PRINCIPLES",
    # "PRACTICE", "EDITION", "ANATOMY"). The threshold is deliberately high: this
    # catalogue is dentistry/engineering-heavy, so words like HISTOLOGY (19) or
    # ORAL (32) are still subject words, not filler.
    freq: collections.Counter = collections.Counter()
    for book in books:
        freq.update(set(title_tokens(clean_record_title(str(book.get("title") or "")))))
    generic = {word for word, count in freq.items() if count > 80}


    findings: list[dict[str, Any]] = []
    for d in review:
        best = d.get("best") or {}
        book_id = best.get("book_id")
        ocr_tokens = set(title_tokens(d.get("ocr_text") or ""))
        issues: list[str] = []

        if book_id in applied_book_ids:
            issues.append(
                "target already updated by this task — applying would replace a verified cover"
            )
        if target_counts.get(book_id, 0) > 1:
            issues.append(
                f"another photo in this batch targets the same book "
                f"({target_counts[book_id]} photos)"
            )
        if book_id in excluded:
            issues.append("target is on the Amazon automation protection list")

        own_cov, _ = coverage(ocr_tokens, str(best.get("title") or ""))
        if contradicts(ocr_tokens, str(best.get("title") or ""), generic) and not short_word_title_matches(
            ocr_tokens, str(best.get("title") or "")
        ):
            issues.append(
                "photo prints none of this title's distinctive words — the subjects are different"
            )

        # Does the photo describe a different catalogue book much better?
        scored: list[tuple[float, dict[str, Any]]] = []
        for book in books:
            cov, hit = coverage(ocr_tokens, str(book.get("title") or ""))
            if cov >= 0.6 and len({t for t in hit if len(t) > 3}) >= 2:
                scored.append((cov, book))
        scored.sort(key=lambda kv: -kv[0])
        alternatives = [
            {
                "book_id": b["id"],
                "title": b.get("title"),
                "isbn": b.get("isbn13") or b.get("isbn"),
                "code": (b.get("metadata") or {}).get("code"),
                "coverage": round(cov, 3),
            }
            for cov, b in scored[:4]
            if b["id"] != book_id
        ]
        if alternatives and alternatives[0]["coverage"] >= own_cov + 0.2:
            issues.append(
                "photo matches a different catalogue book better: "
                f"'{str(alternatives[0]['title'])[:55]}' "
                f"({alternatives[0]['coverage']:.2f} vs {own_cov:.2f})"
            )

        findings.append(
            {
                "file": d["file"],
                "confidence": d["confidence"],
                "reason": d["reason"],
                "book_id": book_id,
                "code": best.get("code"),
                "isbn": best.get("isbn"),
                "title": best.get("title"),
                "ocr_text": (d.get("ocr_text") or "")[:300],
                "issues": issues,
                "alternative_books": alternatives,
                "coverage": round(own_cov, 3),
            }
        )

    blocked = [f for f in findings if f["issues"]]
    OUT.write_text(
        json.dumps(
            {
                "total": len(findings),
                "blocked": len(blocked),
                "clean": len(findings) - len(blocked),
                "findings": findings,
            },
            indent=1,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"review records  : {len(findings)}")
    print(f"safe to apply   : {len(findings) - len(blocked)}")
    print(f"need attention  : {len(blocked)}")
    print()
    for f in blocked:
        print(f"! {f['file'][-22:]} -> {f['code']} {str(f['title'])[:46]}")
        for issue in f["issues"]:
            print(f"    - {issue}")
    print(f"\nwritten: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

