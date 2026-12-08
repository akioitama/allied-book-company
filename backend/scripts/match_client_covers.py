"""Phase 2: match every OCR'd client cover to production books.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.match_client_covers

Read-only. Produces `docs/.client-image-matches.json`, one decision per image.

Matching priority (as specified)
--------------------------------
1. **ISBN** printed on the cover -> exact production ISBN-13/10 match.
2. **Exact title + author** agree with the record.
3. Title + author + **edition** agree.
4. Publisher and other printed details are supporting evidence only.

Confidence rules
----------------
`high`   - the book identity is proven: an ISBN match, or the title AND author
           agree exactly while every other printed detail is consistent, and no
           second catalogue book is a credible rival.
`medium` - strong but incomplete evidence (e.g. title matches but the author is
           not printed on the cover), or a rival exists but is clearly worse.
`low`    - weak or contradictory evidence, or several books fit equally.

A vague title similarity alone never produces a high-confidence match, and a tie
between two or more books is always medium/low (manual review), never a guess.
"""

from __future__ import annotations

import asyncio
import collections
import json
import re
import sys
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import Store
from app.services.cover_import.title_match import norm_text, title_similarity

ROOT = Path(__file__).resolve().parents[2]
OCR = ROOT / "docs" / ".client-image-ocr.json"
EXCLUSIONS = ROOT / "docs" / ".amazon-cover-exclusions.json"
OUT = ROOT / "docs" / ".client-image-matches.json"

# Cover text that describes the edition/marketing, not the book's identity.
COVER_NOISE = {
    "EDITION", "INTERNATIONAL", "STUDENT", "SOUTH", "ASIAN", "PAKISTAN", "INDIA",
    "INDIAN", "LOW", "PRICE", "FREE", "WITH", "ONLINE", "ACCESS", "RESOURCES",
    "COMPLIMENTARY", "EBOOK", "CD", "DVD", "ROM", "TEXTBOOK", "RESTRICTED",
    "AUTHORIZED", "SALE", "NEW", "REVISED", "SERIES", "VOL", "VOLUME", "PUBLISHERS",
    "PUBLISHER", "PVT", "LTD", "PRESS", "ORIGINAL", "COLOUR", "COLOR", "FULL",
    "MULTICOLOUR", "ILLUSTRATED", "GLOBAL", "EVOLVE", "ELSEVIER", "COM", "WWW",
    "ISBN", "COPY", "PHOTOCOPY", "NOT", "FOR", "SALE", "ONLY", "AND", "THE", "THIS",
    "OF", "A", "AN", "TO", "IN", "ON", "OR", "BY", "IS",
}
STOP = {"A", "AN", "THE", "OF", "AND", "OR", "FOR", "TO", "IN", "ON", "WITH", "BY", "ED", "EDITION", "NEW", "REVISED", "VOL", "VOLUME"}


def _isbn10_valid(value: str) -> bool:
    if len(value) != 10 or not value[:9].isdigit():
        return False
    total = sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(value))
    return total % 11 == 0


def isbn_variants(*values: Optional[str]) -> set[str]:
    out: set[str] = set()
    for value in values or ():
        text = re.sub(r"[^0-9Xx]", "", str(value or "")).upper()
        if len(text) == 13 and text.isdigit():
            out.add(text)
            body = text[3:12]
            total = sum((1 if i % 2 == 0 else 3) * int(d) for i, d in enumerate(body))
            check = (10 - total % 10) % 10
            out.add(body + ("X" if check == 10 else str(check)))
        elif len(text) == 10 and _isbn10_valid(text):
            out.add(text)
            body = "978" + text[:9]
            total = sum((1 if i % 2 == 0 else 3) * int(d) for i, d in enumerate(body))
            out.add(body + str((10 - total % 10) % 10))
    return {v for v in out if v}


def plausible_isbn(value: str) -> bool:
    """Valid check digit and a real 978/979 prefix - rejects barcode fragments
    like `137029814` or template numbers like `0123456789`."""
    text = re.sub(r"[^0-9Xx]", "", value or "")
    if len(text) == 13:
        if not text.isdigit() or text[:3] not in ("978", "979"):
            return False
        total = sum((1 if i % 2 == 0 else 3) * int(d) for i, d in enumerate(text[:12]))
        return (10 - total % 10) % 10 == int(text[12])
    return len(text) == 10 and _isbn10_valid(text.upper())


def words(text: str) -> list[str]:
    return [w for w in norm_text(text).split() if w]


# Publisher imprints and marketing phrases that appear on covers but are not part
# of a book's title. (Kept deliberately explicit rather than guessed at runtime.)
PUBLISHER_MARKS = {
    "PEARSON", "WILEY", "ELSEVIER", "MOSBY", "SPRINGER", "CENGAGE", "MCGRAW", "HILL",
    "LIPPINCOTT", "WOLTERS", "KLUWER", "SAUNDERS", "CRC", "TAYLOR", "FRANCIS",
    "CAMBRIDGE", "OXFORD", "PALGRAVE", "ROUTLEDGE", "SAGE", "BLOOMSBURY", "MACMILLAN",
    "CBS", "JAYPEE", "ARYA", "KALYANI", "NAROSA", "VIKAS", "SCHAUM", "KATSON",
    "PARAS", "PEE", "UNIVERSITIES", "PUBLISHERS", "PUBLISHING", "PVT", "LTD", "INC",
    "INDIA", "PAKISTAN", "ASIA", "ASIAN", "INTERNATIONAL", "GLOBAL", "SOUTH",
}

# Cover/marketing phrases that carry no identity.
MARKETING = {
    "BASED", "ALWAYS", "THESE", "BOOK", "BOOKS", "LEARNING", "DIGITAL", "ONLINE",
    "RESOURCES", "CURRICULUM", "COMPLIMENTARY", "ACCESS", "FREE", "WITH", "NEW",
    "UPDATED", "REVISED", "COMPLETE", "GUIDE", "INCLUDES", "INCLUDING", "STUDENT",
    "STUDENTS", "TEACHER", "TEACHERS", "EXAM", "EXAMS", "PREP", "PRACTICE", "TESTS",
    "QUESTIONS", "ANSWERS", "SOLVED", "YEARS", "EDITION", "SECOND", "THIRD", "FOURTH",
    "FIFTH", "SIXTH", "SEVENTH", "EIGHTH", "NINTH", "TENTH", "FIRST", "VOLUME",
    "SERIES", "PART", "COPY", "SAMPLE", "PREVIEW", "SPECIMEN", "NOT", "FOR", "SALE",
}



ORDINAL_WORDS = {
    "FIRST": 1, "SECOND": 2, "THIRD": 3, "FOURTH": 4, "FIFTH": 5, "SIXTH": 6,
    "SEVENTH": 7, "EIGHTH": 8, "NINTH": 9, "TENTH": 10, "ELEVENTH": 11,
    "TWELFTH": 12, "THIRTEENTH": 13, "FOURTEENTH": 14, "FIFTEENTH": 15,
    "SIXTEENTH": 16, "SEVENTEENTH": 17, "EIGHTEENTH": 18, "NINETEENTH": 19,
    "TWENTIETH": 20,
}


def repair_ocr_words(text: str, vocabulary: set[str]) -> str:
    """Repair the two ways OCR breaks words on a cover.

    * glued   - `PRINCIPLESAND` -> `PRINCIPLES AND`, `FUN DAMENTALSOF` -> `FUNDAMENTALS OF`
    * split   - `LIN EARSYSTEMS` -> `LINEAR SYSTEMS`

    Both repairs only produce words that exist in the catalogue/cover vocabulary,
    so nothing is invented.
    """
    parts = text.split()
    out: list[str] = []
    index = 0
    while index < len(parts):
        token = parts[index]
        # Try joining with the next one or two fragments to a known word.
        joined = False
        for span in (3, 2):
            if index + span <= len(parts):
                candidate = "".join(parts[index:index + span])
                if candidate in vocabulary:
                    out.append(candidate)
                    index += span
                    joined = True
                    break
        if joined:
            continue
        # Try splitting one glued token (left part must be a real word).
        if len(token) > 7 and token not in vocabulary:
            for cut in range(3, len(token) - 2):
                left, right = token[:cut], token[cut:]
                if left in vocabulary and len(right) >= 3:
                    out.extend([left, right])
                    joined = True
                    break
        if not joined:
            out.append(token)
        index += 1
    return " ".join(out)


def expand_glued(text: str, vocabulary: set[str]) -> str:
    """Backwards-compatible alias kept for callers/tests."""
    return repair_ocr_words(text, vocabulary)



def normalise_editions(text: str) -> str:
    """`FIFTH EDITION` -> `5TH EDITION`, so word and digit forms compare equal."""
    out = text
    for word, number in ORDINAL_WORDS.items():
        out = re.sub(rf"\b{word}\b", f"{number}TH", out)
    # Volume numbering: OCR reads Roman "PART II" as "PART 11" and "PART-I" as
    # "PART I". Normalising both sides makes Part I and Part II distinguishable.
    out = re.sub(r"\bPART\s*[- ]?\s*11\b", "PART II", out)
    out = re.sub(r"\bPART\s*[- ]?\s*1\b", "PART I", out)
    out = re.sub(r"\bPART\s*[- ]?\s*2\b", "PART II", out)
    out = re.sub(r"\bPART\s*[- ]?\s*3\b", "PART III", out)
    out = re.sub(r"\bPART\s*[- ]?\s*I\b", "PART I", out)
    return out


def title_tokens(text: str) -> list[str]:
    return [w for w in words(text) if w not in STOP]


def edition_of(text: str) -> Optional[int]:
    """Edition number printed anywhere in the text ('5TH EDITION' -> 5)."""
    up = norm_text(text)
    found = re.findall(r"(\d{1,2})\s*(?:ST|ND|RD|TH)?\s*(?:EDITION|ED)\b", up)
    if found:
        return int(found[0])
    found = re.findall(r"\b(?:EDITION|ED)\s*(\d{1,2})\b", up)
    if found:
        return int(found[0])
    return None


def surname_tokens(text: str) -> set[str]:
    """Author words as printed (used to confirm an author line, not full names)."""
    return {w for w in title_tokens(text) if len(w) > 2}


def author_in_text(author: str, text_words: set[str]) -> bool:
    """True when the record's author appears in the cover text.

    Catalogue authors are surnames or initials-plus-surname ("TOUFEXIS",
    "VACANTE"); OCR gives "Vijay Prakash". We require the record's significant
    author tokens to appear as whole words on the cover.

    Publisher names are ignored on purpose: an author field that holds an imprint
    ("PEARSON", "DK") would otherwise "confirm" any cover from that publisher.
    """
    sig = [t for t in title_tokens(author) if len(t) > 2 and t not in PUBLISHER_MARKS]
    if not sig:
        return False
    if all(token in PUBLISHER_MARKS for token in title_tokens(author)):
        return False
    return all(t in text_words for t in sig) if len(sig) <= 2 else any(t in text_words for t in sig)



def clean_record_title(title: str) -> str:
    """The catalogue title without its descriptive/marketing tail.

    Records carry long suffixes that are not the book's title:
    "TEXTBOOK OF DENTAL MATERIALS (COMPLIMENTARY ONLINE STUDENT RESOURCE)",
    "QUICK REVIEW SERIES … WITH LAST 20 YEARS' SOLVED QUESTIONS". Those words are
    removed here so they cannot be mistaken for a competing subject.
    """
    text = norm_text(title)
    # Drop parenthetical groups entirely.
    previous = None
    while previous != text:
        previous = text
        text = re.sub(r"\([^)]*\)", " ", text)
    # Drop a trailing marketing clause introduced by WITH / INCLUDING / BASED ON.
    text = re.sub(r"\b(WITH|INCLUDING|BASED ON|ALONG WITH|SUPPLEMENTARY)\b.*$", "", text)
    # Volume numbering must compare like-for-like with the cover ("PART-I" vs "PART I").
    text = re.sub(r"\bPART\s*[- ]?\s*(\d)\b", lambda m: f"PART {m.group(1)}", text)
    return re.sub(r"\s+", " ", text).strip()


def sibling_contrast(book: dict[str, Any], books: list[dict[str, Any]], index: dict[str, set[int]]) -> set[str]:
    """Words that distinguish this record from near-identical sibling titles.

    For "QUICK REVIEW SERIES FOR BDS 4TH YEAR PROSTHODONTICS …" the siblings are
    the other QUICK REVIEW volumes; the words they use and this one does not
    ("PAEDODONTICS", "ORTHODONTICS") are the discriminating vocabulary.
    """
    own = set(title_tokens(clean_record_title(book.get("title") or "")))
    if len(own) < 3:
        return set()
    # Candidate siblings: titles sharing at least 70% of this record's words.
    counts: collections.Counter = collections.Counter()
    for token in own:
        for position in index.get(token, ()):
            counts[position] += 1
    threshold = max(3, int(len(own) * 0.7))
    contrast: set[str] = set()
    for position, shared in counts.items():
        if shared < threshold:
            continue
        other = books[position]
        if other.get("id") == book.get("id"):
            continue
        other_words = set(title_tokens(clean_record_title(other.get("title") or "")))
        contrast |= other_words - own
    return contrast


def score_candidate(cover: dict[str, Any], book: dict[str, Any]) -> dict[str, Any]:
    """How well one catalogue row explains the cover text."""
    # Both sides are normalised the same way before comparison.
    cover_text = normalise_editions(cover["text_normalised"])
    cover_words = set(words(cover_text))

    # The catalogue pads titles with marketing text ("(COMPLIMENTARY E-BOOK …)",
    # "WITH LAST 25 YEARS' SOLVED PAPERS"). Those words are not part of the book's
    # identity and must not count against a otherwise perfect title match.
    book_title_tokens = [
        t for t in title_tokens(clean_record_title(book.get("title") or ""))
        if t not in COVER_NOISE
    ]
    book_title_tokens = [t for t in book_title_tokens if not t.isdigit() or t not in {"1", "2"}]

    matched = [t for t in book_title_tokens if t in cover_words]
    title_coverage = len(matched) / len(book_title_tokens) if book_title_tokens else 0.0
    title_sig = len([t for t in book_title_tokens if len(t) > 2 and not t.isdigit()])
    similarity = title_similarity(book.get("title"), cover_text)

    # Coverage alone rewards a *long* record title for sharing generic series
    # words ("QUICK REVIEW SERIES", "BDS 4TH YEAR") and can rank a wrong sibling
    # above the right one. The discriminating words are the subject words the
    # cover prints that belong to *other books' titles* - for "… PROSTHODONTICS …"
    # the sibling "… CONSERVATIVE DENTISTRY AND ENDODONTICS" is contradicted.
    # Author names and publisher marks are excluded: they describe the object,
    # not the title, and would otherwise look like contradictions.
    cover_subject = {
        t for t in title_tokens(cover_text)
        if t not in COVER_NOISE
        and t not in PUBLISHER_MARKS
        and t not in MARKETING
        and len(t) > 3
        and t not in cover["author_publisher_words"]
    }
    own_words = set(book_title_tokens)

    def near(word: str, other: str) -> bool:
        """OCR/plural variants of the same word (`PRINCIPLE`/`PRINCIPLES`)."""
        return word != other and len(word) >= 5 and len(other) >= 5 and (
            word.startswith(other[:5]) or other.startswith(word[:5])
        )

    # A cover word contradicts the record only when another catalogue title really
    # uses it as a subject, it is not a variant of one of this record's words, and
    # it is not a name/publisher mark. Names are the commonest false signal: an
    # author printed on the cover also appears in *other* books' author fields, so
    # it must never be read as a title contradiction.
    # A cover word vetoes the record only when it separates *sibling* volumes:
    # the word must appear in another title that already shares most of this
    # record's words ("QUICK REVIEW SERIES … PAEDODONTICS" vs "… PROSTHODONTICS").
    # A word appearing only in unrelated titles, or in marketing blurb, is not
    # evidence that this record is the wrong book.
    siblings = cover.get("sibling_titles", {}).get(book.get("id"), set())
    unexplained = {
        t for t in cover_subject - own_words
        if t in siblings
        and t not in PUBLISHER_MARKS
        and t not in MARKETING
        and t not in cover["name_words"]
        and not any(near(t, own) for own in own_words)
    }
    explained = cover_subject & own_words

    # Distinctive record words the cover does not print. Treated proportionally:
    # one missing word out of several is normal OCR loss; most of them missing
    # means the cover is a different book.
    distinctive = {
        t for t in book_title_tokens
        if len(t) > 4 and t not in COVER_NOISE and t not in MARKETING and t not in PUBLISHER_MARKS
    }
    distinctive_missing = {
        t for t in distinctive - cover_words
        if not any(near(t, word) or near(word, t) for word in cover_words)
    }
    missing_ratio = len(distinctive_missing) / len(distinctive) if distinctive else 0.0

    # Single-word *subject* disagreement is decisive on cover-shaped evidence:
    # "PAEDODONTICS" vs "PROSTHODONTICS" is a different book, not OCR loss.
    subject_contradiction = bool(unexplained)

    author_hit = author_in_text(book.get("author") or "", cover_words)

    cover_edition = edition_of(cover_text)
    book_edition = edition_of(book.get("title") or "")
    edition_state = "unknown"
    if cover_edition and book_edition:
        edition_state = "match" if cover_edition == book_edition else "conflict"
    elif cover_edition and not book_edition:
        edition_state = "cover_only"

    publisher = str((book.get("metadata") or {}).get("publisher_name") or "")
    publisher_hit = bool(publisher) and any(
        t in cover_words for t in title_tokens(publisher) if len(t) > 2
    )

    isbn_hit = bool(
        isbn_variants(cover["isbns"]) & isbn_variants(book.get("isbn"), book.get("isbn13"))
    )

    score = (
        (3.0 if isbn_hit else 0.0)
        + 2.0 * title_coverage
        + 1.0 * (len(explained) / len(cover_subject) if cover_subject else 0.0)
        - 1.2 * len(unexplained)
        - 1.6 * missing_ratio
        + (1.5 if author_hit else 0.0)
        + (0.4 if edition_state == "match" else 0.0)
        + (0.3 if publisher_hit else 0.0)
    )
    return {
        "book_id": book.get("id"),
        "title": book.get("title"),
        "author": book.get("author"),
        "isbn": book.get("isbn13") or book.get("isbn"),
        "code": (book.get("metadata") or {}).get("code") or (book.get("metadata") or {}).get("sku"),
        "publisher": publisher,
        "cover_source": book.get("cover_source"),
        "isbn_hit": isbn_hit,
        "title_coverage": round(title_coverage, 3),
        "title_tokens": title_sig,
        "explained": sorted(explained),
        "unexplained": sorted(unexplained),
        "distinctive_missing": sorted(distinctive_missing),
        "missing_ratio": round(missing_ratio, 3),
        "author_hit": author_hit,
        "edition_state": edition_state,
        "book_edition": book_edition,
        "cover_edition": cover_edition,
        "publisher_hit": publisher_hit,
        "similarity": similarity,
        "score": round(score, 3),
    }


def decide(scored: list[dict[str, Any]], cover: dict[str, Any]) -> dict[str, Any]:
    """Turn ranked candidates into a verdict + confidence for one cover."""
    if not scored:
        return {"status": "not_found", "confidence": "none", "reason": "no catalogue book shares any title word"}

    scored.sort(key=lambda c: (-c["score"], c["title_coverage"]))
    best = scored[0]
    rivals = [c for c in scored[1:] if c["book_id"] != best["book_id"]]

    # A rival is credible only when it explains the cover as well as the best
    # candidate - not merely when it shares the series prefix.
    def credible(rival: dict[str, Any]) -> bool:
        return (
            rival["title_coverage"] >= 0.75
            and not rival["unexplained"]
            and rival["missing_ratio"] < 0.5
            and rival["score"] >= best["score"] - 0.75
        )

    close = [r for r in rivals if credible(r)]

    # The cover must not say something the chosen record denies. Missing words are
    # tolerated up to half of the distinctive title (normal OCR loss); beyond
    # that the cover is describing a different book.
    contradicted = bool(best["unexplained"]) or best["missing_ratio"] >= 0.5

    # --- 1. printed ISBN ---------------------------------------------------
    if best["isbn_hit"]:
        return {
            "status": "matched", "confidence": "high", "best": best,
            "reason": "ISBN printed on the cover matches this record",
            "rivals": close[:4],
        }

    strong_title = best["title_coverage"] >= 0.75 and best["title_tokens"] >= 2
    weak_title = best["title_coverage"] >= 0.75 and best["title_tokens"] < 2

    if contradicted:
        # The cover names a subject this record does not have (or omits one it
        # does): never a confident match, whatever the overlap looks like.
        if close:
            return {
                "status": "ambiguous", "confidence": "medium", "best": best,
                "reason": (
                    "the printed title is shared by several books and the cover's own "
                    f"subject words ({', '.join(sorted(set(best['unexplained']) | set(best['distinctive_missing']))[:4])}) "
                    "fit none of them cleanly"
                ),
                "rivals": close[:4],
            }
        return {
            "status": "review", "confidence": "low", "best": best,
            "reason": (
                "title partially matches but the cover disagrees with this record: "
                f"unexplained {sorted(best['unexplained'])[:4]}, "
                f"missing {sorted(best['distinctive_missing'])[:4]}"
            ),
            "rivals": [],
        }

    if best["edition_state"] == "conflict" and strong_title:
        return {
            "status": "ambiguous", "confidence": "low", "best": best,
            "reason": (
                f"title matches but the cover shows edition {best['cover_edition']} while the "
                f"record is edition {best['book_edition']}"
            ),
            "rivals": close[:4],
        }

    if strong_title and best["author_hit"] and not close:
        return {
            "status": "matched", "confidence": "high", "best": best,
            "reason": "title and author both agree with this record and no other book fits",
            "rivals": [],
        }

    if strong_title and best["author_hit"] and close:
        names = "; ".join(str(r["title"])[:60] for r in close[:3])
        return {
            "status": "ambiguous", "confidence": "medium", "best": best,
            "reason": f"{len(close) + 1} books match the cover text equally ({names})",
            "rivals": close[:4],
        }

    if strong_title and not best["author_hit"] and not close:
        return {
            "status": "review", "confidence": "medium", "best": best,
            "reason": "title matches, but the cover does not print this record's author",
            "rivals": [],
        }

    if weak_title and best["author_hit"] and not close:
        return {
            "status": "review", "confidence": "medium", "best": best,
            "reason": "short title matches and the author agrees, but the title alone is weak evidence",
            "rivals": [],
        }

    if best["title_coverage"] >= 0.6 and best["author_hit"]:
        return {
            "status": "review", "confidence": "medium", "best": best,
            "reason": "most title words and the author agree, but the title is not fully printed",
            "rivals": close[:4],
        }

    if best["title_coverage"] >= 0.6:
        return {
            "status": "review", "confidence": "low", "best": best,
            "reason": "only a partial title match and no author confirmation",
            "rivals": close[:4],
        }

    return {
        "status": "not_found", "confidence": "none", "best": best,
        "reason": "no catalogue book matches the printed title closely enough",
        "rivals": [],
    }


async def load_books() -> list[dict[str, Any]]:
    async with httpx.AsyncClient(timeout=180, headers={"User-Agent": "AlliedBookCoCoverAudit/1.0"}) as client:
        store = Store(client)
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            page = await store.select(
                "books",
                {"select": "id,title,author,isbn,isbn13,cover_image_url,cover_source,metadata",
                 "order": "id", "limit": "1000", "offset": str(offset)},
            )
            rows.extend(page)
            if len(page) < 1000:
                break
            offset += len(page)
    return rows


def main() -> int:
    ocr = json.loads(OCR.read_text(encoding="utf-8"))["images"]
    books = asyncio.run(load_books())
    print(f"images: {len(ocr)}   catalogue: {len(books)}")

    amazon_ids: set[str] = set()
    if EXCLUSIONS.exists():
        amazon_ids = {
            c["book_id"]
            for c in json.loads(EXCLUSIONS.read_text(encoding="utf-8")).get("confirmed", [])
            if c.get("book_id")
        }
    print(f"Amazon-protected books: {len(amazon_ids)}")

    # Vocabulary used to re-split words OCR glued together. Every catalogue title
    # word plus common cover words, so a split can only produce real words.
    vocabulary: set[str] = set(COVER_NOISE) | set(STOP)
    catalogue_title_words: set[str] = set()
    author_publisher_words: set[str] = set()
    for book in books:
        catalogue_title_words |= set(title_tokens(book.get("title") or ""))
        author_publisher_words |= set(title_tokens(book.get("author") or ""))
        author_publisher_words |= set(
            title_tokens(str((book.get("metadata") or {}).get("publisher_name") or ""))
        )
    vocabulary |= catalogue_title_words | author_publisher_words
    by_id: dict[str, dict[str, Any]] = {book["id"]: book for book in books}
    # A word that is both a title word and an author/publisher name must stay
    # usable as title evidence, so publishers never mask a real subject word.
    author_publisher_only = author_publisher_words - catalogue_title_words
    # Names: words the catalogue uses as authors/publishers that are NOT ordinary
    # title vocabulary. These appear on covers (the author line) and must never be
    # mistaken for a title contradiction.
    name_words = author_publisher_only
    # Words used by several catalogue titles are real subject vocabulary; a word
    # that appears in only one or two titles is more likely an OCR artifact
    # ("SAND" from "PRINCIPLES AND", "DIS" from "DIS-TRIBUTORS") than a subject.
    title_word_freq: collections.Counter = collections.Counter()
    for book in books:
        title_word_freq.update(set(title_tokens(clean_record_title(book.get("title") or ""))))
    # A word is *discriminating* only if it is specific: used by a handful of
    # titles. "HEALTH" (122 titles) or "TEXT" (34) describe nothing; a word used
    # by 2–12 titles separates sibling volumes ("PAEDODONTICS" vs
    # "PROSTHODONTICS") and is exactly the evidence that must veto a wrong match.
    subject_words = {
        word for word, count in title_word_freq.items()
        if 2 <= count <= 12 and len(word) > 4
    }

    # Index by content word so each cover is scored against a short candidate list.
    index: dict[str, set[int]] = collections.defaultdict(set)
    for position, book in enumerate(books):
        for token in title_tokens(f"{book.get('title') or ''} {book.get('author') or ''}"):
            index[token].add(position)

    decisions: dict[str, Any] = {}
    for name, record in sorted(ocr.items()):
        raw_text = " ".join(line["text"] for line in record["lines"])
        # Repair OCR artifacts before any comparison: glued words and word-form
        # editions ("FIFTH EDITION" == "5TH ED").
        text = normalise_editions(expand_glued(norm_text(raw_text), vocabulary))
        isbns = [value for value in (record.get("isbn_candidates") or []) if plausible_isbn(value)]
        cover = {
            "text": text,
            "text_normalised": text,
            "isbns": isbns,
            "catalogue_title_words": catalogue_title_words,
            "author_publisher_words": author_publisher_only,
            "name_words": name_words,
            "subject_words": subject_words,
        }

        seeds: set[int] = set()
        for token in title_tokens(text):
            seeds |= index.get(token, set())

        scored = [score_candidate(cover, books[pos]) for pos in seeds]
        # A printed ISBN can identify a book that shares no title words with the
        # OCR, so ISBN candidates are added independently of the word index.
        if isbns:
            wanted: set[str] = set()
            for value in isbns:
                wanted |= isbn_variants(value)
            for book in books:
                if isbn_variants(book.get("isbn"), book.get("isbn13")) & wanted:
                    scored.append(score_candidate(cover, book))
        # de-duplicate by book id, keeping the best score
        unique: dict[str, dict[str, Any]] = {}
        for candidate in scored:
            current = unique.get(candidate["book_id"])
            if current is None or candidate["score"] > current["score"]:
                unique[candidate["book_id"]] = candidate
        scored = list(unique.values())

        # Contrast vocabulary for the shortlisted books: the words that separate
        # them from their closest sibling titles. Computed only for the candidates
        # that survived, so the cost stays small.
        sibling_map: dict[str, set[str]] = {}
        for candidate in sorted(scored, key=lambda c: -c["score"])[:12]:
            book = by_id[candidate["book_id"]]
            sibling_map[book["id"]] = sibling_contrast(book, books, index)
        cover["sibling_titles"] = sibling_map
        scored = [score_candidate(cover, by_id[c["book_id"]]) for c in scored]

        verdict = decide(scored, cover)
        best = verdict.get("best") or {}
        protected = bool(best.get("book_id")) and best["book_id"] in amazon_ids
        decisions[name] = {
            "file": name,
            "ocr_isbns": isbns,
            "ocr_text": text[:600],
            "mean_confidence": record.get("mean_confidence", 0),
            "orientation": record.get("orientation"),
            "width": record.get("width"),
            "height": record.get("height"),
            "sha256": record.get("sha256"),
            "status": verdict["status"],
            "confidence": verdict["confidence"],
            "reason": verdict["reason"],
            "best": best or None,
            "rivals": verdict.get("rivals", []),
            "amazon_protected": protected,
        }

    OUT.write_text(json.dumps({"decisions": decisions}, indent=1, ensure_ascii=False), encoding="utf-8")
    counts = collections.Counter((d["status"], d["confidence"]) for d in decisions.values())
    print("\nstatus / confidence:")
    for (status, confidence), count in sorted(counts.items()):
        print(f"  {status:11s} {confidence:7s} {count}")
    print(f"amazon-protected among matches: {sum(1 for d in decisions.values() if d['amazon_protected'])}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


