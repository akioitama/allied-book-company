"""Curated publisher / imprint / distributor relationships.

Why this exists: the strict gate used to compare two publisher strings and
declare a conflict whenever they differed. In job 9e91d516 that produced 43
false conflicts, because the stock sheet and the source were naming *the same
publishing house* by different labels:

    WILEY                  vs  "For Dummies"              (a Wiley imprint)
    WORLD SCIENTIFIC       vs  "WSPC"                     (abbreviation)
    DE GRUYTER PUBLISHING  vs  "Birkhäuser"               (a De Gruyter imprint)
    TAYLOR & FRANCIS       vs  "Routledge"/"CRC Press"    (T&F imprints)
    BLOOMSBURY             vs  "Fairchild Books"          (a Bloomsbury imprint)

Design rules — deliberately conservative:

* The mapping is **explicit and curated**. Similar-looking names are NOT
  treated as equivalent; only pairs listed here are related.
* Four relationship kinds are reported: `same`, `imprint`, `distributor`,
  `conflict`. `unknown` means "not in the table" and is never agreement.
* Every lookup returns the rule that fired, so the decision is auditable.
* No I/O, standard library only — trivially testable.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Optional

SAME = "same"
IMPRINT = "imprint"
DISTRIBUTOR = "distributor"
DIFFERENT = "conflict"
UNKNOWN = "unknown"
MISSING = "missing"

# Kinds that positively agree. `distributor`/`missing` are neutral; `unknown`
# is "not positively matched" (review-only); `conflict` contradicts.
POSITIVE = {SAME, IMPRINT}


@dataclass(frozen=True)
class PublisherMatch:
    kind: str
    rule: str = ""

    @property
    def is_positive(self) -> bool:
        return self.kind in POSITIVE

    @property
    def is_conflict(self) -> bool:
        return self.kind == DIFFERENT

    @property
    def is_neutral(self) -> bool:
        return self.kind in (DISTRIBUTOR, MISSING)


def norm_publisher(value: Optional[str]) -> str:
    """Comparison form: upper-case, punctuation-free, legal suffixes removed.

    `"Storey Publishing, LLC"` -> `"STOREY"`; `"Taylor & Francis Ltd."` ->
    `"TAYLOR AND FRANCIS"`. Those suffixes carry no identity.

    A suffix is only stripped when something remains, so `"CRC Press"` never
    collapses to `""` (which would read as "one side states no publisher").
    Diacritics are folded so `Birkhäuser` matches `BIRKHAUSER`.
    """
    t = unicodedata.normalize("NFKD", (value or "").upper())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = t.replace("&", " AND ")
    t = re.sub(r"[^A-Z0-9 ]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    for suffix in (
        "PUBLISHING GROUP", "PUBLISHING", "PUBLISHERS", "PUBLISHER",
        "LLC", "LTD", "LIMITED", "INC", "INCORPORATED", "PLC", "COMPANY", "CO",
    ):
        stripped = re.sub(rf"\b{re.escape(suffix)}\b", " ", t).strip()
        stripped = re.sub(r"\s+", " ", stripped)
        if stripped:
            t = stripped
    return re.sub(r"\s+", " ", t).strip()


def _family_key(value: Optional[str]) -> str:
    """Normalised name with a trailing lone ``PRESS`` also removed.

    `norm_publisher` keeps `CRC PRESS` intact (so it is never blank), but for
    family lookup `CRC PRESS`, `CRC` and `Routledge` are the same group.
    """
    name = norm_publisher(value)
    if not name:
        return ""
    stripped = re.sub(r"\bPRESS\b", " ", name)
    stripped = re.sub(r"\s+", " ", stripped).strip()
    return stripped or name


# ---------------------------------------------------------------------------
# Parent -> imprints. A name's family id is looked up in every set; two names
# with the same id are the same publishing group.
# Only add a pair when the publisher's own documentation supports it.
# ---------------------------------------------------------------------------
_FAMILIES: dict[str, set[str]] = {
    "taylor-francis": {
        "TAYLOR AND FRANCIS", "TANDF",
        "ROUTLEDGE", "CRC", "FOCAL", "AUERBACH", "AUERBACH PUBLICATIONS",
        "APPLE ACADEMIC", "ROUTLEDGE INDIA", "PRODUCTIVITY",
    },
    "wiley": {
        "WILEY", "WILEY BLACKWELL", "BLACKWELL", "JOSSEY BASS",
        "FOR DUMMIES", "DUMMIES", "ACSESS", "WILEY INTERSCIENCE", "SYBEX",
    },
    "world-scientific": {"WORLD SCIENTIFIC", "WSPC"},
    "de-gruyter": {
        "DE GRUYTER", "BIRKHAUSER", "BIRKHAUSER VERLAG", "ONTOBROS",
    },
    "bloomsbury": {
        "BLOOMSBURY", "FAIRCHILD", "FAIRCHILD BOOKS", "METHUEN", "BERG",
    },
    "simon-schuster": {"SIMON AND SCHUSTER", "ANDREWS MCMEEL"},
    "pearson": {
        "PEARSON", "PEARSON EDUCATION", "PEACHPIT", "PRENTICE HALL",
        "ALLYN AND BACON", "LONGMAN", "ADDISON WESLEY",
    },
    "hachette": {"HACHETTE", "OCTOPUS", "MITCHELL BEAZLEY", "ORION", "QUERCUS"},
    "springer": {"SPRINGER", "SPRINGER VERLAG", "SPRINGER NATURE", "APRESS"},
    "elsevier": {
        "ELSEVIER", "ACADEMIC", "BUTTERWORTH HEINEMANN", "NEWNES",
        "MORGAN KAUFMANN", "SYNGRESS",
    },
}

# Abbreviations: same house, no imprint relationship needed.
_ALIASES: dict[str, str] = {
    "WSPC": "WORLD SCIENTIFIC",
    "TANDF": "TAYLOR AND FRANCIS",
    "OUP": "OXFORD UNIVERSITY PRESS",
    "CUP": "CAMBRIDGE UNIVERSITY PRESS",
    "TATA MCGRAW HILL": "MCGRAW HILL",
    "CABI": "CAB INTERNATIONAL",
}

# Resellers / aggregators: they distribute books other houses publish.
_DISTRIBUTORS = {
    "AMAZON", "AMAZON UK", "AMAZON COM", "AMAZON US",
    "NBN", "NBN INTERNATIONAL", "INGRAM", "BAKER AND TAYLOR",
    "LITTLEHAMPTON", "GRANTHAM", "LH", "MCMILLAN",
}


def _family_of(name: str) -> Optional[str]:
    for family, members in _FAMILIES.items():
        if name in members:
            return family
    return None


def _canonical(name: str) -> str:
    return _ALIASES.get(name, name)


def classify_publisher(stock: Optional[str], source: Optional[str]) -> PublisherMatch:
    """Relationship between the stock sheet's publisher and the source's."""
    a_raw, b_raw = norm_publisher(stock), norm_publisher(source)
    if not a_raw or not b_raw:
        return PublisherMatch(MISSING, "one side states no publisher")

    if a_raw == b_raw:
        return PublisherMatch(SAME, "identical after normalisation")

    a, b = _canonical(a_raw), _canonical(b_raw)
    if a == b:
        return PublisherMatch(SAME, f"alias {a_raw!r} == {b_raw!r}")
    if a in b or b in a:
        return PublisherMatch(SAME, "one name contains the other")

    if a_raw in _DISTRIBUTORS or b_raw in _DISTRIBUTORS:
        return PublisherMatch(
            DISTRIBUTOR, "a distributor/aggregator is recorded, not a publisher"
        )

    fa, fb = _family_of(_family_key(a_raw)), _family_of(_family_key(b_raw))
    if fa and fb and fa == fb:
        return PublisherMatch(
            IMPRINT, f"same publishing group ({fa}): {a_raw!r} ~ {b_raw!r}"
        )
    if fa and fb:
        return PublisherMatch(DIFFERENT, f"different groups ({fa} vs {fb})")

    return PublisherMatch(
        UNKNOWN, f"no curated relationship for {a_raw!r} vs {b_raw!r}"
    )


def is_known_publisher(value: Optional[str]) -> bool:
    """True when the name appears in the curated table (any role)."""
    name = norm_publisher(value)
    if not name:
        return False
    return bool(_family_of(_canonical(name)) or name in _DISTRIBUTORS)

    t = (value or "").upper().replace("&", " AND ")
    t = re.sub(r"[^A-Z0-9 ]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    for suffix in (
        "PUBLISHING GROUP", "PUBLISHING", "PUBLISHERS", "PUBLISHER",
        "LLC", "LTD", "LIMITED", "INC", "INCORPORATED", "PLC", "COMPANY", "CO",
        "PRESS", "BOOKS",
    ):
        t = re.sub(rf"\b{re.escape(suffix)}\b", " ", t)
    return re.sub(r"\s+", " ", t).strip()
