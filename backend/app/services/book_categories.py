"""Map stock-sheet CATEGORY/SUBJECT pairs onto the live category taxonomy.

The sheet uses its own spelling; the `categories` table stores flattened leaf
shelves as `"<parent-slug>--<leaf-slug>"`. The two drift in three ways, all seen
in the real inventory:

* a parent was renamed — the sheet says `MEDICINE & HEALTH SCIENCE`, the table
  says `medicine-and-healthcare`;
* a leaf name has a typo — `MECHATRONICS & CONTROL ENGG.`, `CYBER SECUIRTY`,
  `INDUSTRIAL ENGINEERNG`, `ARTIFICAL INTELLIGENCE`;
* an abbreviation — `TELECOMMUNICATION ENGG`, `GYNY AND OBS`, `MLT`.

Everything is resolved through explicit, auditable tables below. Nothing is
guessed from "similar" names: an unknown pair is returned as unresolved so the
importer can report it instead of silently dropping the assignment.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Optional

# ---------------------------------------------------------------------------
# Sheet spellings -> live parent slug.
# ---------------------------------------------------------------------------
PARENT_ALIASES: dict[str, str] = {
    "medicine-and-health-science": "medicine-and-healthcare",
    "medicine-and-health": "medicine-and-healthcare",
    "books-for-school": "books-for-school",
}

# ---------------------------------------------------------------------------
# Sheet leaf spellings -> live leaf slug (typos / abbreviations in the sheet).
# ---------------------------------------------------------------------------
LEAF_ALIASES: dict[str, str] = {
    "cyber-secuirty": "cyber-security",
    "industrial-engineerng": "industrial-engineering",
    "mechatronics-and-control-engg": "mechatronics-and-control-engineering",
    "telecommunication-engg": "telecommunication-engineering",
    "artifical-intelligence": "artificial-intelligence",
    "gyny-and-obs": "gyn-and-obs",
    "medical-lab-technology-mlt": "medical-lab-technology",
    "paediatrics": "pediatrics",
    "respiratory-disease": "respiratory-diseases",
    # singular/plural variants of the SAME shelf, under the SAME parent:
    "fine-arts": "fine-art",
    "metallurgy-and-materials-science": "metallurgy-and-material-science",
    # a subject the sheet files under SOCIAL SCIENCES but the taxonomy keeps
    # under its own parent; the leaf itself is unambiguous.
    "politics-and-international-relations": "political-science-and-ir",
}


def slugify(value: Optional[str]) -> str:
    """`SCIENCE & TECHNOLOGY` -> `science-and-technology` (matches categories.slug)."""
    t = (value or "").upper().replace("&", " AND ")
    return re.sub(r"[^A-Z0-9]+", "-", t).strip("-").lower()


def category_slug(category: Optional[str], subject: Optional[str]) -> str:
    """The live leaf slug a (CATEGORY, SUBJECT) pair should map onto."""
    parent = slugify(category)
    parent = PARENT_ALIASES.get(parent, parent)
    leaf = slugify(subject)
    leaf = LEAF_ALIASES.get(leaf, leaf)
    return f"{parent}--{leaf}" if leaf else parent


@dataclass(frozen=True)
class Assignment:
    """One stock-sheet category/subject assignment for one CODE."""

    code: str
    category: str
    subject: str
    slug: str

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.code, self.category, self.subject)


@dataclass
class Resolution:
    """Result of mapping a set of assignments onto known category ids."""

    resolved: dict[str, str]          # slug -> category id
    unresolved: list[Assignment]      # no matching category row


def resolve_assignments(
    assignments: Iterable[Assignment],
    slug_to_id: dict[str, str],
) -> Resolution:
    """Attach category ids to assignments; collect the ones with no match."""
    resolved: dict[str, str] = {}
    unresolved: list[Assignment] = []
    for a in assignments:
        cid = slug_to_id.get(a.slug)
        if cid:
            resolved[a.slug] = cid
        else:
            unresolved.append(a)
    return Resolution(resolved=resolved, unresolved=unresolved)


def group_by_code(assignments: Iterable[Assignment]) -> dict[str, list[Assignment]]:
    """One entry per CODE, with duplicate assignments collapsed.

    Duplicates are compared on the *resolved slug*, not the raw text, so
    "SCIENCE & TECHNOLOGY / AGRICULTURE" and "science & technology / agriculture"
    count as the one assignment they describe.
    """
    out: dict[str, dict[str, Assignment]] = {}
    for a in assignments:
        out.setdefault(a.code, {})[a.slug] = a
    return {
        code: sorted(v.values(), key=lambda x: (x.category, x.subject))
        for code, v in out.items()
    }
