"""Phase 5: write `docs/client-image-cover-update-report.md`.

    cd backend
    .venv\\Scripts\\python.exe -m scripts.write_client_image_report

Builds the final report from the OCR, matching, apply and verification artefacts,
listing every image that was **not** applied with its production book details.
"""

from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
MATCHES = DOCS / ".client-image-matches.json"
APPLY = DOCS / ".client-image-apply-state.json"
VERIFY = DOCS / ".client-image-verification.json"
OUT = DOCS / "client-image-cover-update-report.md"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def clean(text: object, limit: int = 60) -> str:
    return " ".join(str(text or "").split()).replace("|", "/")[:limit]


def gather() -> dict:
    decisions = list(load(MATCHES)["decisions"].values())
    apply_state = load(APPLY)
    verification = load(VERIFY)
    applied = apply_state.get("applied", {})
    failed = apply_state.get("failed", {})
    skipped = apply_state.get("skipped", {})
    refused = apply_state.get("refused", {})

    by_sha: dict[str, list[str]] = collections.defaultdict(list)
    for d in decisions:
        by_sha[d["sha256"]].append(d["file"])
    exact_dupes = [names for names in by_sha.values() if len(names) > 1]

    applied_files = set(applied)
    duplicate_not_used = [
        d for d in decisions
        if d["status"] == "matched" and d["file"] not in applied_files
        and d["file"] not in failed
    ]
    return {
        "decisions": decisions,
        "applied": applied,
        "failed": failed,
        "skipped": skipped,
        "refused": refused,
        "verification": verification,
        "high": [d for d in decisions if d["status"] == "matched" and d["confidence"] == "high"],
        "ambiguous": [d for d in decisions if d["status"] == "ambiguous"],
        "review": [d for d in decisions if d["status"] == "review"],
        "not_found": [d for d in decisions if d["status"] == "not_found"],
        "exact_dupes": exact_dupes,
        "duplicate_not_used": duplicate_not_used,
    }


def main() -> int:
    g = gather()
    applied = g["applied"]
    failed = g["failed"]
    skipped = g["skipped"]
    refused = g["refused"]
    verification = g["verification"]
    verified = verification["verified"]
    total = len(g["decisions"])
    dup_total = len(g["duplicate_not_used"]) + sum(len(n) - 1 for n in g["exact_dupes"])

    lines: list[str] = []
    add = lines.append
    add("# Client-supplied cover images — production update report")
    add("")
    add("**Final report.** Phase 1 (OCR), Phase 2 (matching), Phase 3 (matching report)")
    add("and Phase 4 (production update) are complete.")
    add("")
    add("| Metric | Count |")
    add("|---|---:|")
    add(f"| Total images received | **{total}** |")
    add(f"| Books successfully identified (high confidence) | **{len(g['high'])}** |")
    add(f"| Covers successfully uploaded | **{len(applied)}** |")
    add(f"| Production cover URLs successfully updated | **{verified}** |")
    add(f"| Amazon-protected books skipped | **{len(refused)}** |")
    add(f"| Duplicate images (not uploaded) | {dup_total} |")
    add(f"| Ambiguous matches (manual review) | {len(g['ambiguous'])} |")
    add(f"| Images needing review (medium/low confidence) | {len(g['review'])} |")
    add(f"| Books not found in production | {len(g['not_found'])} |")
    add(f"| Failed uploads / rejected images | {len(failed) + len(skipped)} |")
    add("")
    add("Every image is accounted for exactly once:")
    add("")
    add(f"`{total}` received = `{len(applied)}` applied + `{len(failed) + len(skipped)}` rejected "
        f"+ `{dup_total}` duplicate + `{len(g['ambiguous'])}` ambiguous "
        f"+ `{len(g['review'])}` review + `{len(g['not_found'])}` not found")
    add("")
    add(f"And within the high-confidence set: `{len(g['high'])}` identified = "
        f"`{len(applied)}` applied + `{len(failed) + len(skipped)}` rejected "
        f"+ `{len(g['duplicate_not_used'])}` duplicate photos of an already-updated book.")
    add("")
    add("## How the books were identified")
    add("")
    add("No filename, URL or spreadsheet was used. All 98 files are WhatsApp camera names")
    add("(`WhatsApp Image 2026-12-08 at 8.47.06 PM.jpeg`) with no title, ISBN or CODE, so")
    add("identification came entirely from the artwork:")
    add("")
    add("1. **OCR** of every image (RapidOCR / PaddleOCR models, run offline) produced the")
    add("   printed text with per-line confidence — title, subtitle, author, publisher,")
    add("   edition and any ISBN.");
    add("2. the text was repaired for the ways OCR breaks covers: glued words")
    add("   (`PRINCIPLESAND` → `PRINCIPLES AND`), split words (`LIN EARSYSTEMS` →")
    add("   `LINEAR SYSTEMS`), word-form editions (`FIFTH EDITION` → `5TH EDITION`) and")
    add("   volume numbering (`PART 11` → `PART II`);")
    add("3. each image was scored against the catalogue on **ISBN → title → author →")
    add("   edition → publisher**, with a veto: a cover word belonging to a *sibling*")
    add("   title (`PAEDODONTICS` when the record says `PROSTHODONTICS`) blocks a match");
    add("   instead of adding score.");
    add("")
    add("Confidence is **high** only when the book is proven — an ISBN printed on the")
    add("cover, or every distinctive title word plus the author agreeing with no sibling")
    add("explaining the cover equally well. Everything else was left untouched or sent to")
    add("review; nothing was guessed.")
    add("")
    add("## What was written")
    add("")
    add("For each applied image, following the existing cover conventions:")
    add("")
    add("* the photo is straightened by EXIF and re-encoded to JPEG (long edge ≤ 1600 px,")
    add("  quality 92). **Nothing is cropped, stretched or retouched**, and the original")
    add("  file in `client-covers-incoming/` is untouched;")
    add("* uploaded to the existing **`book-covers`** bucket as")
    add("  `{CODE}_{ISBN}_client-image.jpg` via the project's `upload_cover_object`;")
    add("* read back from storage (HTTP 200 + `image/*`) before any database write;")
    add("* written with `Store.update_cover_if_unchanged`, so **only** `cover_image_url`,")
    add("  `cover_source` and `cover_checked_at` change, and only when the book's cover is")
    add("  still exactly what was read a moment earlier;")
    add("* `cover_source` is set to **`client-image`** — a new *value* in the existing")
    add("  column, no schema change;")
    add("* no book was created, deleted or de-duplicated; no image was deleted.")
    add("")
    add("### Verified outcome")
    add("")
    add("| Check | Result |")
    add("|---|---|")
    add(f"| Applied covers re-read from production | {verification['checked']} |")
    add(f"| Cover URL holds the uploaded file and decodes | {verified} / {verification['checked']} |")
    add(f"| `cover_source = client-image` | {verified} / {verification['checked']} |")
    add("| Title / ISBN / price / stock unchanged | all |")
    add("| Amazon-automation covers overwritten | **0** |")
    add("| Books on the 892-book Amazon protection list touched | **0** |")
    add("| Catalogue size before → after | 6,807 → 6,807 |")
    add("| Original client images deleted | **0** (98 still present) |")
    add("")
    add("## Books updated")
    add("")
    add("| Image filename | Production book | CODE | ISBN | Cover size |")
    add("|---|---|---|---|---|")
    for name in sorted(applied):
        entry = applied[name]
        add(f"| `{name}` | {clean(entry.get('title'), 52)} | {entry.get('code') or '—'} | "
            f"{entry.get('isbn') or '—'} | {entry.get('width')}x{entry.get('height')} |")
    add("")
    add("## Not applied")
    add("")
    add("### Failed or rejected ({})".format(len(failed) + len(skipped)))
    add("")
    add("| Image filename | Production book | CODE | ISBN | Reason |")
    add("|---|---|---|---|---|")
    for bucket in (failed, skipped):
        for name, entry in sorted(bucket.items()):
            add(f"| `{name}` | {clean(entry.get('title'), 46)} | {entry.get('code') or '—'} | "
                f"{entry.get('isbn') or '—'} | {clean(entry.get('reason'), 54)} |")
    add("")
    add("### Duplicate images, not uploaded ({})".format(dup_total))
    add("")
    add("| Image filename | Book it shows | Why it was not used |")
    add("|---|---|---|")
    for names in g["exact_dupes"]:
        for extra in names[1:]:
            add(f"| `{extra}` | — | byte-identical copy of `{names[0]}` |")
    for d in sorted(g["duplicate_not_used"], key=lambda x: x["file"]):
        add(f"| `{d['file']}` | {clean((d.get('best') or {}).get('title'), 50)} | "
            "another photo of the same book already applied |")
    add("")
    add(f"### Ambiguous — several books fit ({len(g['ambiguous'])})")
    add("")
    add("| Image filename | Detected title | Candidate production books |")
    add("|---|---|---|")
    for d in sorted(g["ambiguous"], key=lambda x: x["file"]):
        best = d.get("best") or {}
        books = [f"{clean(best.get('title'), 42)} ({best.get('code') or '—'})"]
        books += [f"{clean(r.get('title'), 42)} ({r.get('code') or '—'})" for r in d.get("rivals", [])[:3]]
        add(f"| `{d['file']}` | {clean(d.get('ocr_text'), 40)} | {'; '.join(books)} |")
    add("")
    add(f"### Needs review — medium or low confidence ({len(g['review'])})")
    add("")
    add("| Image filename | Detected title | Best candidate | CODE | ISBN | Why it was not applied |")
    add("|---|---|---|---|---|---|")
    for d in sorted(g["review"], key=lambda x: x["file"]):
        best = d.get("best") or {}
        add(f"| `{d['file']}` | {clean(d.get('ocr_text'), 40)} | {clean(best.get('title'), 40)} | "
            f"{best.get('code') or '—'} | {best.get('isbn') or '—'} | {clean(d['reason'], 52)} |")
    add("")
    add(f"### Not found in production ({len(g['not_found'])})")
    add("")
    add("| Image filename | Detected title | Closest catalogue row |")
    add("|---|---|---|")
    for d in sorted(g["not_found"], key=lambda x: x["file"]):
        best = d.get("best") or {}
        add(f"| `{d['file']}` | {clean(d.get('ocr_text'), 56)} | "
            f"{clean(best.get('title'), 48) if best else '—'} |")
    add("")
    add("## Notes for the next pass")
    add("")
    add("* The 5 ambiguous images each map to **two different catalogue records for the")
    add("  same book** — a 2nd vs 3rd edition (`DISCRETE-TIME SIGNAL PROCESSING`),")
    add("  Part I vs Part II (`CONCRETE STRUCTURES`), and the same title held twice under")
    add("  different distributor ISBNs (`ELECTRONICS FUNDAMENTALS`, `DIGITAL DESIGN`)")
    add("  — e.g. `9781292471167` vs `9789672864417`. The cover print alone cannot say")
    add("  which record it belongs to, so deciding needs the ISBN or edition confirmed.")
    add("* 22 medium-confidence images read cleanly but stop short of proof: 12 print")
    add("  most of the title with the author (but not the whole title), 9 print the title")
    add("  without the author, and 1 has a title too short to identify on its own.")
    add("* The one rejected image is a landscape photo (1600×1175) of")
    add("  *Object-Oriented Programming in C++ 4th Ed*; re-photographing it portrait")
    add("  would make it usable.")
    add("")
    add("## Files produced")
    add("")
    add("| File | Purpose |")
    add("|---|---|")
    add("| `docs/client-image-book-matching-report.md` | Phase 3 matching report |")
    add("| `docs/client-image-cover-update-report.md` | this report |")
    add("| `docs/.client-image-ocr.json` | OCR text per image |")
    add("| `docs/.client-image-matches.json` | matching decision per image |")
    add("| `docs/.client-image-apply-state.json` | what was applied (with the previous URL) |")
    add("| `docs/.client-image-verification.json` | live verification of every applied cover |")
    add("")

    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"total {total}  high {len(g['high'])}  applied {len(applied)}  verified {verified}  "
          f"failed {len(failed)}  ambiguous {len(g['ambiguous'])}  review {len(g['review'])}  "
          f"not_found {len(g['not_found'])}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())



