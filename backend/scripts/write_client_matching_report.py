"""Phase 3: write `docs/client-image-book-matching-report.md` (read-only).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.write_client_matching_report

Turns `docs/.client-image-matches.json` into the reviewable table the task asks
for: every image, what was read from it, the book it was matched to, the
confidence and the status. Nothing in production is touched.
"""

from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[2]
MATCHES = ROOT / "docs" / ".client-image-matches.json"
OCR = ROOT / "docs" / ".client-image-ocr.json"
OUT = ROOT / "docs" / "client-image-book-matching-report.md"

STATUS_LABEL = {
    ("matched", "high"): "Identified — high confidence",
    ("review", "medium"): "Needs review — medium confidence",
    ("review", "low"): "Needs review — low confidence",
    ("ambiguous", "medium"): "Ambiguous — several books fit",
    ("ambiguous", "low"): "Ambiguous — confidence too low",
    ("not_found", "none"): "Not found in production",
}


def one_line(text: str, limit: int = 70) -> str:
    cleaned = " ".join((text or "").split()).replace("|", "/")
    return cleaned[:limit]


def build_parts(decisions: list[dict], ocr: dict) -> dict:
    total = len(decisions)
    counts = collections.Counter((d["status"], d["confidence"]) for d in decisions)
    high = [d for d in decisions if d["status"] == "matched"]
    ambiguous = [d for d in decisions if d["status"] == "ambiguous"]
    review = [d for d in decisions if d["status"] == "review"]
    not_found = [d for d in decisions if d["status"] == "not_found"]
    isbn_matches = [d for d in high if (d.get("best") or {}).get("isbn_hit")]
    title_matches = [d for d in high if not (d.get("best") or {}).get("isbn_hit")]

    by_sha: dict[str, list[str]] = collections.defaultdict(list)
    for d in decisions:
        by_sha[d["sha256"]].append(d["file"])
    exact_dupes = [names for names in by_sha.values() if len(names) > 1]

    by_target: dict[str, list[dict]] = collections.defaultdict(list)
    for d in high:
        by_target[(d["best"] or {}).get("book_id")].append(d)
    same_book = {book: items for book, items in by_target.items() if len(items) > 1}

    return {
        "total": total,
        "counts": counts,
        "high": high,
        "ambiguous": ambiguous,
        "review": review,
        "not_found": not_found,
        "isbn_matches": isbn_matches,
        "title_matches": title_matches,
        "exact_dupes": exact_dupes,
        "same_book": same_book,
        "readable": sum(1 for r in ocr.values() if r["readable"]),
        "unreadable_text": sum(1 for d in decisions if len((d.get("ocr_text") or "").split()) < 4),
    }


def main() -> int:
    decisions = list(json.loads(MATCHES.read_text(encoding="utf-8"))["decisions"].values())
    ocr = json.loads(OCR.read_text(encoding="utf-8"))["images"]
    p = build_parts(decisions, ocr)

    lines: list[str] = []
    add = lines.append
    add("# Client-supplied cover images — book matching report")
    add("")
    add("**Phase 3 of the client-image cover task.** Produced *before* any production")
    add("change. Nothing below has been uploaded or applied yet: only `high`-confidence")
    add("matches go on to Phase 4, and every other image is listed here for a human.")
    add("")
    add("Images are read from `client-covers-incoming/` read-only — never renamed, moved")
    add("or deleted. **Filenames were never used to identify a book**: all 98 are WhatsApp")
    add("camera names (`WhatsApp Image 2026-12-08 at 8.47.06 PM.jpeg`) carrying no title,")
    add("ISBN or CODE. Identification is from OCR of the artwork plus catalogue matching.")
    add("")
    add("## Summary")
    add("")
    add("| Metric | Count |")
    add("|---|---:|")
    add(f"| Total images received | **{p['total']}** |")
    add(f"| Readable images | {p['readable']} / {p['total']} |")
    add(f"| Successfully identified (high confidence) | **{len(p['high'])}** |")
    add(f"| — of which exact **ISBN** match | {len(p['isbn_matches'])} |")
    add(f"| — of which title + author match | {len(p['title_matches'])} |")
    add(f"| Ambiguous (two or more books fit) | {len(p['ambiguous'])} |")
    add(f"| Needs review — medium confidence | {len([d for d in p['review'] if d['confidence'] == 'medium'])} |")
    add(f"| Needs review — low confidence | {len([d for d in p['review'] if d['confidence'] == 'low'])} |")
    add(f"| Images with too little readable text | {p['unreadable_text']} |")
    add(f"| Books not found in production | {len(p['not_found'])} |")
    add(f"| Duplicate images (identical bytes) | {sum(len(n) - 1 for n in p['exact_dupes'])} |")
    add(f"| Images pointing at a book another image already targets | {sum(len(v) - 1 for v in p['same_book'].values())} |")
    add("")
    add("Confidence is *high* only when the book's identity is **proven**: an ISBN printed")
    add("on the cover, or a title whose distinctive words all agree together with the")
    add("author and no catalogue sibling explains the cover as well. A vague title")
    add("similarity, a shared series prefix (`QUICK REVIEW SERIES FOR BDS 4TH YEAR …`), or")
    add("a tie between two records is never high confidence.")
    add("")
    add("## Decision counts")
    add("")
    add("| Status | Confidence | Images |")
    add("|---|---|---:|")
    for (status, confidence), count in sorted(p["counts"].items()):
        add(f"| {status} | {confidence} | {count} |")
    add("")
    add("## Every image")
    add("")
    add("| Image filename | Detected title | Detected ISBN | Matched production book | Confidence | Status |")
    add("|---|---|---|---|---|---|")
    for d in sorted(decisions, key=lambda x: x["file"]):
        best = d.get("best") or {}
        detected = one_line(d.get("ocr_text") or "", 56)
        isbn = (d.get("ocr_isbns") or [""])[0] or "—"
        matched = (
            one_line(f"{best.get('title')} — {best.get('author')}", 58) if best else "—"
        )
        status = STATUS_LABEL.get((d["status"], d["confidence"]), d["status"])
        add(f"| `{d['file']}` | {detected} | {isbn} | {matched} | {d['confidence']} | {status} |")
    add("")
    add("## Duplicates")
    add("")
    if p["exact_dupes"]:
        add("Identical files (same SHA-256) — only one is used:")
        add("")
        for names in p["exact_dupes"]:
            add(f"* {', '.join('`' + n + '`' for n in names)}")
    else:
        add("No byte-identical duplicates.")
    add("")
    if p["same_book"]:
        add("Different photos of the **same book** — one is chosen per book so a book is")
        add("never written twice:")
        add("")
        for book_id, items in p["same_book"].items():
            title = (items[0].get("best") or {}).get("title")
            add(f"* **{one_line(str(title), 60)}** — {len(items)} images:")
            for item in items:
                add(f"  * `{item['file']}` (score {item['best']['score']})")
    add("")
    add("## Ambiguous matches (manual review required)")
    add("")
    add("| Image | Detected title | Candidates that fit |")
    add("|---|---|---|")
    for d in sorted(p["ambiguous"], key=lambda x: x["file"]):
        best = d.get("best") or {}
        names = [f"{one_line(str(best.get('title')), 46)} — {best.get('author')}"]
        names += [one_line(str(r.get("title")), 46) for r in d.get("rivals", [])[:3]]
        add(f"| `{d['file']}` | {one_line(d.get('ocr_text'), 46)} | {'; '.join(names)} |")
    add("")
    add("## Needs review")
    add("")
    add("| Image | Detected title | Best candidate | Why it is not applied |")
    add("|---|---|---|---|")
    for d in sorted(p["review"], key=lambda x: x["file"]):
        best = d.get("best") or {}
        add(
            f"| `{d['file']}` | {one_line(d.get('ocr_text'), 44)} | "
            f"{one_line(str(best.get('title')), 44)} | {one_line(d['reason'], 70)} |"
        )
    add("")
    add("## Not found in production")
    add("")
    add("| Image | Detected title | Closest catalogue row |")
    add("|---|---|---|")
    for d in sorted(p["not_found"], key=lambda x: x["file"]):
        best = d.get("best") or {}
        add(
            f"| `{d['file']}` | {one_line(d.get('ocr_text'), 58)} | "
            f"{one_line(str(best.get('title')), 50) if best else '—'} |"
        )
    add("")

    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"total {p['total']}  high {len(p['high'])}  ambiguous {len(p['ambiguous'])} "
          f"review {len(p['review'])}  not_found {len(p['not_found'])}")
    print(f"exact duplicates: {p['exact_dupes']}")
    print(f"books targeted by several images: {len(p['same_book'])}")
    print(f"written: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


