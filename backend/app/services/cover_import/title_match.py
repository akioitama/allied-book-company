"""Title comparison that understands shortened main titles.

An exact ISBN is still mandatory; this module only refines the *descriptive*
comparison used after the ISBN is proven.

Two measurements:

* `title_similarity` — the strict score already used for Amazon (word overlap +
  character similarity). A source that lists only the main title scores low here,
  because the sheet's subtitle adds many words.
* `main_title_match` — the specific, narrow case: the sheet's full title starts
  with the source's title *as a whole phrase* (`Fruit Crops Diagnosis and
  Management…` vs `Fruit Crops`). That is the same book with a shorter main
  title, which Google Books (and some publisher records) routinely publish.

It never turns a mismatch into a match by itself: the caller still requires the
ISBN, and every other available field (author, publisher, year, edition) is
compared separately and any contradiction still sends the row to review.
"""

from __future__ import annotations

import difflib
import re

# Words that carry no identity ("the", "and", "edition"…) — ignored when scoring.
TITLE_STOPWORDS = {
    "a", "an", "the", "of", "and", "or", "for", "to", "in", "on", "with", "by",
    "ed", "edition", "new", "revised", "vol", "volume",
}


def norm_text(value: str | None) -> str:
    """Upper-case, punctuation-free, whitespace-collapsed comparison form."""
    t = (value or "").upper().replace("&", " AND ")
    t = re.sub(r"[^A-Z0-9 ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def title_tokens(value: str | None) -> set[str]:
    return {w for w in norm_text(value).split() if w and w not in TITLE_STOPWORDS}


def title_similarity(a: str | None, b: str | None) -> float:
    """0..1 similarity of the significant words (plus character similarity)."""
    na, nb = norm_text(a), norm_text(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta, tb = title_tokens(a), title_tokens(b)
    token_score = len(ta & tb) / len(ta | tb) if ta and tb else 0.0
    char_score = difflib.SequenceMatcher(None, na, nb).ratio()
    return round(max(token_score, char_score), 3)

# A shortened title must carry at least this many words to be trusted
# ("The Olive" is fine; a single generic word would be too weak on its own).
MIN_SHORT_TITLE_WORDS = 2
# …and the sheet title must continue from it (this many extra words at minimum).
MIN_EXTRA_WORDS = 1


def main_title_match(sheet_title: str | None, source_title: str | None) -> bool:
    """True when one title is the other plus a subtitle/tail (whole-phrase prefix)."""
    sheet = norm_text(sheet_title)
    source = norm_text(source_title)
    if not sheet or not source or sheet == source:
        return False
    short, long_ = (source, sheet) if len(source) <= len(sheet) else (sheet, source)
    if len(short.split()) < MIN_SHORT_TITLE_WORDS:
        return False
    if not long_.startswith(short + " "):
        return False
    return len(long_.split()) - len(short.split()) >= MIN_EXTRA_WORDS


def title_agreement(sheet_title: str | None, source_title: str | None) -> tuple[bool, float, str]:
    """(agrees, strict_similarity, how) — `how` is `exact`, `main-title` or ``."""
    sheet = norm_text(sheet_title)
    source = norm_text(source_title)
    if not sheet or not source:
        return False, 0.0, ""
    similarity = title_similarity(sheet_title, source_title)
    if sheet == source:
        return True, similarity, "exact"
    if main_title_match(sheet_title, source_title):
        return True, similarity, "main-title"
    return False, similarity, ""
