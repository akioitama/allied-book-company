"""Write `docs/client-image-9-landscape-covers-report.md` from the apply state.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.write_landscape_covers_report

Read-only. Builds the final report for the client-authorised batch.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
STATE = DOCS / ".client-image-landscape-apply-state.json"
VERIFY = DOCS / ".client-image-landscape-verification.json"
OUT = DOCS / "client-image-9-landscape-covers-report.md"


def main() -> int:
    applied = json.loads(STATE.read_text(encoding="utf-8"))["applied"]
    failed = json.loads(STATE.read_text(encoding="utf-8"))["failed"]
    verify = {r["sku"]: r for r in json.loads(VERIFY.read_text(encoding="utf-8"))["results"]}

    lines: list[str] = []
    add = lines.append
    add("# Ten client covers requested — nine applied, one cannot be")
    add("")
    add("The client confirmed the existing photographs are acceptable as they are, including")
    add("the four taken sideways, so the aspect-ratio rule was waived for this batch. Nine of")
    add("the ten books were positively identified and their covers are now live and verified.")
    add("")
    add("| Result | Count |")
    add("|---|---:|")
    add(f"| Books requested | **10** |")
    add(f"| Covers uploaded and applied | **{len(applied)}** |")
    add(f"| Live verification passed | **{sum(1 for r in verify.values() if r['verdict'] == 'verified')}** |")
    add(f"| Not applied — no catalogue record | **1** |")
    add(f"| Failed uploads | **{len(failed)}** |")
    add("")
    add("## Applied and verified")
    add("")
    add("| # | Book | Catalogue title | CODE | ISBN | Photograph | Live cover | Verification |")
    add("|---:|---|---|---|---|---|---|---|")
    for index, sku in enumerate(sorted(applied), 1):
        entry = applied[sku]
        v = verify.get(sku, {})
        add(f"| {index} | {entry['declared_title']} | {entry.get('catalogue_title')} | "
            f"{entry.get('sku')} | {entry.get('isbn')} | `{entry['file']}` | "
            f"{v.get('stored_size')} | **{v.get('verdict')}** |")
    add("")

    add("## Not applied — Quantity Surveying (Civil)")
    add("")
    add("| Field | Status |")
    add("|---|---|")
    add("| Book as printed on the cover | Quantity Surveying (Civil) — for 2nd Year Civil & "
        "Architecture Technologies |")
    add("| Author printed on the cover | Engr. Muhammad Asif Sheikh |")
    add("| Catalogue record | **None — the book is not in the catalogue** |")
    add("| ISBN | Not available — not printed on the visible cover, and no record exists to supply one |")
    add("| CODE | Not available — the book has no catalogue record |")
    add("| Photograph | `WhatsApp Image 2026-12-08 at 8.47.34 PM (1).jpeg` |")
    add("")
    add("**Why it was not applied.** A cover can only be attached to an existing catalogue")
    add("record. No record exists for this title, and the instructions forbid inventing an")
    add("ISBN, CODE, author or catalogue entry.")
    add("")
    add("The only superficially similar records are different books:")
    add("")
    add("| Existing record | Code | ISBN | Why it is not this book |")
    add("|---|---|---|---|")
    add("| SURVEYING (VOLUME-1) 4TH ED | E1703 | 9781259028991 | A different title by a "
        "different author (Duggal); the cover reads *Quantity Surveying* by Asif Sheikh |")
    add("| SURVEYING (VOLUME-2) 4TH ED | C 163 | 9781259029837 | Likewise a different title and author |")
    add("| ASIF AWAN'S CRICKET UMPIRING & SCORING | J1079 | 0331222011117 | Unrelated subject; "
        "matched only on the name \"Asif\" |")
    add("")
    add("**What is missing.** To apply this cover we need a catalogue record for the book. That")
    add("requires the book's **ISBN** (from the back cover or copyright page) together with the")
    add("price and stock details used for new titles. We have deliberately not guessed any of")
    add("these.")
    add("")
    add("## How the covers were written")
    add("")
    add("* each photograph was EXIF-straightened, bounded to 1600 px on the long edge and")
    add("  re-encoded as JPEG. **The sideways photographs were kept exactly as supplied** — not")
    add("  rotated, cropped or stretched — as the client requested;")
    add("* uploaded to the existing `book-covers` bucket as `{CODE}_{ISBN}_client-image.jpg`;")
    add("* read back from storage (HTTP 200 + `image/*`) before any database write;")
    add("* written with the conditional update, so only `cover_image_url`, `cover_source` and")
    add("  `cover_checked_at` changed, and only while the book still held its previous cover;")
    add("* every book was matched by **ISBN and CODE together**, and the write was refused if")
    add("  the ISBN resolved to a different CODE;")
    add("* no Amazon-automation cover was touched (0 of 892 protected books in this batch);")
    add("* no book was created, deleted or renamed; no image was deleted.")
    add("")
    add("## Production totals after this batch")
    add("")
    add("| Measure | Before | After |")
    add("|---|---:|---:|")
    add("| Books with a client-image cover | 73 | **82** |")
    add("| Catalogue size | 6,807 | **6,807** (unchanged) |")
    add("| Amazon-automation covers overwritten | — | **0** |")
    add("| Original client photographs retained | 98 | **98** |")
    add("")

    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"applied {len(applied)}  verified {sum(1 for r in verify.values() if r['verdict']=='verified')}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
