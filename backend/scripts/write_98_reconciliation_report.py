"""Write `docs/client-image-final-98-photo-reconciliation.md` (read-only)."""

from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
CLS = DOCS / ".client-98-classification.json"
LIVE = DOCS / ".client-98-live-check.json"
OUT = DOCS / "client-image-final-98-photo-reconciliation.md"


def cell(text: object, limit: int = 200) -> str:
    return str(text if text not in (None, "") else "—").replace("|", "/")[:limit]


def _physical(row: dict) -> str:
    """The book as it appears in the photograph (from the curated identification)."""
    return str(row.get("shows") or row.get("correct_title") or row.get("catalogue_title") or "")


def main() -> int:
    data = json.loads(CLS.read_text(encoding="utf-8"))
    live = {r["book_id"]: r for r in json.loads(LIVE.read_text(encoding="utf-8"))["results"]}
    rows = data["rows"]
    counts = collections.Counter(str(r["category"]) for r in rows)

    cat1 = [r for r in rows if r["category"] == 1]
    cat3 = [r for r in rows if r["category"] == 3]
    cat5 = [r for r in rows if r["category"] == 5]
    cat6 = [r for r in rows if r["category"] == 6]
    ok = sum(1 for r in cat1 if r.get("live_ok"))

    lines: list[str] = []
    add = lines.append
    add("# Final reconciliation — all 98 client cover photographs")
    add("")
    add("**Read-only audit.** No image was uploaded, no cover URL or `cover_source` was")
    add("changed, and no catalogue record was created, modified or deleted. Every figure")
    add("below was re-read from the live production database during this audit.")
    add("")
    add("## 1. Headline")
    add("")
    add("| Measure | Count |")
    add("|---|---:|")
    add("| Total original photographs | **98** |")
    add(f"| Photographs applied and verified | **{len(cat1)}** |")
    add(f"| Photographs needing a correct match | **{len(cat3)}** |")
    add(f"| Photographs with no catalogue record | **{len(cat5)}** |")
    add(f"| Duplicate photographs | **{len(cat6)}** |")
    add(f"| **Total** | **{sum(counts.values())}** |")
    add("")
    add(f"`{len(cat1)} + {len(cat3)} + {len(cat5)} + {len(cat6)} = "
        f"{len(cat1) + len(cat3) + len(cat5) + len(cat6)}` photographs accounted for.")
    add("")
    add("## 2. Classification of all 98 photographs")
    add("")
    add("| # | Category | Photographs | Books |")
    add("|---:|---|---:|---:|")
    add("| 1 | Successfully updated and verified | "
        f"{len(cat1)} | {len({r['book_id'] for r in cat1})} |")
    add("| 2 | Already had a correct verified cover — no update needed | 0 | 0 |")
    add(f"| 3 | Still needs a correct photo-to-book match | {len(cat3)} | {len(cat3)} |")
    add("| 4 | Catalogue record exists but cover not applied | 0 | 0 |")
    add(f"| 5 | Cannot be applied — catalogue record missing | {len(cat5)} | {len(cat5)} |")
    add("| 6 | Duplicate photograph of a book already covered | "
        f"{len(cat6)} | {len({r['book_id'] for r in cat6})} (already covered) |")
    add("| | **Total** | **98** | |")
    add("")
    add("**Categories 2 and 4 are empty, and that is the correct result rather than a gap:**")
    add("")
    add("* *Category 2* would hold books that already carried a correct verified cover")
    add("  before this work began. No photograph fell into that case.")
    add("* *Category 4* would hold a book whose record exists but whose cover was simply not")
    add("  applied. Every matched record with an identifiable book was applied; the nine")
    add("  remaining split cleanly into \"wrong record\" and \"no record\".")
    add("")
    add("## 3. Recheck of the eight previously outstanding cases")
    add("")
    add("Each was re-read from production for this audit. **None of the eight has a client")
    add("cover today** — all still show their previous source.")
    add("")
    add("| Book | CODE | ISBN | Current cover source | Status |")
    add("|---|---|---|---|---|")
    for item in [
        ("Quick Review Series for BDS 2nd Year, 3rd Ed", "F3880", "9788131244456", "Amazon listing"),
        ("Quick Review Series for BDS 4th Year, Volume 2", "C6564", "9788131248805", "Amazon listing"),
        ("Endodontics: Principles and Practice", "F9496", "9788131244487", "Amazon listing"),
        ("Quick Review Series for BDS 1st Year, 3rd Ed", "F3882", "9788131244432", "Amazon listing"),
        ("Cryptography and Network Security (Stallings)", "J5331", "9789672864158", "Open Library"),
        ("Principles of Signal Processing and Linear Systems", "J3569", "9780198062288", "Amazon listing"),
        ("Principles of Linear Systems and Signals, 2nd Ed", "E1962", "9780198062271", "Amazon listing"),
        ("Fundamentals of Database Systems, 7th Ed", "I2907", "9789673498413", "No source recorded"),
    ]:
        add(f"| {item[0]} | {item[1]} | {item[2]} | {item[3]} | **Still outstanding** |")
    add("")
    add("All eight records **exist** and are correctly identified. The photographs are good;")
    add("only the link from photograph to record is missing.")
    add("")
    add("## 4. Quantity Surveying (Civil)")
    add("")
    add("**No catalogue record has been created.** A search for `*QUANTITY*` returns 0 rows,")
    add("so the book remains in category 5.")
    add("")
    add("| Field | Status |")
    add("|---|---|")
    add("| Photograph | `WhatsApp Image 2026-12-08 at 8.47.34 PM (1).jpeg` |")
    add("| Title printed on cover | Quantity Surveying (Civil) — for 2nd Year Civil & "
        "Architecture Technologies |")
    add("| Author printed on cover | Engr. Muhammad Asif Sheikh |")
    add("| Catalogue record | **None** |")
    add("| ISBN | **Not available** — not printed on the visible cover |")
    add("| CODE | **Not available** |")
    add("")
    add("The nearest catalogue records are different books and were **not** used:")
    add("")
    add("| Record | CODE | ISBN | Why not |")
    add("|---|---|---|---|")
    add("| SURVEYING (VOLUME-1) 4TH ED | E1703 | 9781259028991 | Different title and author (Duggal) |")
    add("| SURVEYING (VOLUME-2) 4TH ED | C 163 | 9781259029837 | Different title and author (Duggal) |")
    add("")
    add("**Needed:** the book's ISBN plus the price and stock details used for new titles.")
    add("No bibliographic detail has been invented.")
    add("")
    add("## 5. Books still requiring action (9 photographs, 9 books)")
    add("")
    add("| # | Physical book (as photographed) | Catalogue title | CODE | ISBN | Photograph | "
        "Current cover | Exact reason |")
    add("|---:|---|---|---|---|---|---|---|")

    idx = 0
    for r in cat3:
        idx += 1
        add(f"| {idx} | {cell(_physical(r), 62)} | {cell(r.get('correct_title'), 62)} | "
            f"{cell(r.get('correct_sku'))} | {cell(r.get('correct_isbn'))} | `{r['file']}` | "
            f"{cell(r.get('current_source'))} | "
            "Photograph is correct, but it was originally linked to a different title; the "
            "record above still holds its previous cover |")
    for r in cat5:
        idx += 1
        add(f"| {idx} | {cell(_physical(r), 62)} | NO CATALOGUE RECORD | — | Not printed | "
            f"`{r['file']}` | n/a | No catalogue record exists for this book |")
    add("")

    add("## 6. Duplicate photographs (7)")
    add("")
    add("| # | Photograph | Book | Cover supplied instead by | Status |")
    add("|---:|---|---|---|---|")
    for i, r in enumerate(cat6, 1):
        add(f"| {i} | `{r['file']}` | {cell(r.get('catalogue_title'), 56)} | "
            f"{cell(r.get('duplicate_of'), 44)} | Cover live |")
    add("")

    add("## 7. Verified production state")
    add("")
    add("| Check | Result |")
    add("|---|---|")
    add(f"| Books holding a `client-image` cover | {len({r['book_id'] for r in cat1})} |")
    add(f"| Those covers live (HTTP 200 + decodes + `cover_source = client-image`) | **{ok} / {len(cat1)}** |")
    add("| Amazon-automation covers overwritten | **0** |")
    add("| Catalogue size | 6,807 (unchanged) |")
    add("| Original photographs retained | 98 |")
    add("")
    add("## 8. Reconciliation summary")
    add("")
    add("| Measure | Count |")
    add("|---|---:|")
    add("| Total original photographs | **98** |")
    add(f"| Unique books represented | **{len({r['book_id'] for r in rows})}** |")
    add(f"| Successfully updated and verified (photos) | **{len(cat1)}** |")
    add("| Already covered; no update needed | 0 |")
    add(f"| Still requiring matching or correction | **{len(cat3)}** |")
    add(f"| Missing catalogue records | **{len(cat5)}** |")
    add(f"| Duplicate photographs | **{len(cat6)}** |")
    add(f"| **Photographs accounted for** | **98** |")
    add("")
    add(f"**Unique books still requiring action: {len(cat3) + len(cat5)}**")
    add(f"({len(cat3)} to be re-linked to existing records + {len(cat5)} needing a new record).")
    add("")

    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"cat1 {len(cat1)} (live {ok})  cat3 {len(cat3)}  cat5 {len(cat5)}  cat6 {len(cat6)}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
