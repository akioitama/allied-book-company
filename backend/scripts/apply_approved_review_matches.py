"""Apply the approved manual-review matches (client authorisation, 37 records).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.apply_approved_review_matches            # dry run
    .venv\\Scripts\\python.exe -m scripts.apply_approved_review_matches --apply

The client explicitly approved applying all 37 manual-review matches. This script
applies them through the same validated workflow as the main batch
(`apply_client_image_covers.apply_one`): re-encode -> validate with the project's
`validate_cover` -> upload to `book-covers` as `{CODE}_{ISBN}_client-image.jpg`
-> read back -> `update_cover_if_unchanged` (only the three cover columns).

Ten of the 37 are withheld because approval cannot make them correct. Each is
listed in `WITHHELD` with the reason, and the audit that produced it is
`scripts/audit_pending_review_matches.py`:

  * the photo depicts a different book that exists in the catalogue
    (`CRYPTOGRAPHY AND NETWORK SECURITY` vs `PRINCIPLES OF HORTICULTURE`);
  * the photo names a different volume/edition (`BDS 1ST YEAR` vs `BDS 3RD YEAR`);
  * the target already received a verified cover from photo A, so applying photo
    B would overwrite it for no gain;
  * two photos target the same book (only one can be written);
  * the target is on the Amazon automation protection list.

They are reported, not applied. Nothing is silently dropped.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import Store
from scripts.apply_client_image_covers import apply_one, plan_targets

ROOT = Path(__file__).resolve().parents[2]
MATCHES = ROOT / "docs" / ".client-image-matches.json"
EXCLUSIONS = ROOT / "docs" / ".amazon-cover-exclusions.json"
AUDIT = ROOT / "docs" / ".client-image-review-audit.json"
STATE = ROOT / "docs" / ".client-image-review-apply-state.json"

# Files withheld from the approval, with the reason that approval cannot cure.
WITHHELD: dict[str, str] = {
    "WhatsApp Image 2026-12-08 at 8.47.15 PM (2).jpeg":
        "photo is a QUICK REVIEW SERIES volume; the proposed book is PATHOLOGY "
        "ILLUSTRATED (different subject) and it is also Amazon-protected",
    "WhatsApp Image 2026-12-08 at 8.47.18 PM.jpeg":
        "photo is QUICK REVIEW SERIES FOR BDS 4TH YEAR VOLUME 2; the proposed book is "
        "TEXTBOOK OF ENDODONTICS WITH CD (different subject)",
    "WhatsApp Image 2026-12-08 at 8.47.23 PM.jpeg":
        "photo is ENDODONTICS PRINCIPLES AND PRACTICE (SHENOY); two other catalogue "
        "records match better than the proposed F9496",
    "WhatsApp Image 2026-12-08 at 8.47.29 PM (2).jpeg":
        "photo reads BDS 1ST YEAR; the proposed book is BDS 3RD YEAR, and that book "
        "already received a verified cover from another photo",
    "WhatsApp Image 2026-12-08 at 8.47.59 PM.jpeg":
        "photo is CRYPTOGRAPHY AND NETWORK SECURITY (Stallings); the proposed book is "
        "PRINCIPLES OF HORTICULTURE — a different book entirely",
    "WhatsApp Image 2026-12-08 at 8.48.13 PM (1).jpeg":
        "photo reads PRINCIPLES OF SIGNAL PROCESSING AND LINEAR SYSTEMS, a different "
        "catalogue title from the proposed PRINCIPLES OF LINEAR SYSTEMS AND SIGNALS",
    "WhatsApp Image 2026-12-08 at 8.47.11 PM.jpeg":
        "this book already received a verified cover from another photo in the "
        "approved batch; applying this one would only replace it",
    "WhatsApp Image 2026-12-08 at 8.47.32 PM.jpeg":
        "this book already received a verified cover from another photo in the "
        "approved batch; applying this one would only replace it",
    "WhatsApp Image 2026-12-08 at 8.48.14 PM.jpeg":
        "byte-different duplicate of the 8.48.13 PM (2) MICROWAVE ENGINEERING photo; "
        "one cover per book",
}


def load_state() -> dict[str, Any]:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {"applied": {}, "failed": {}, "skipped": {}, "withheld": {}}


def save_state(state: dict[str, Any]) -> None:
    STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")


async def main(args: argparse.Namespace) -> int:
    decisions = list(json.loads(MATCHES.read_text(encoding="utf-8"))["decisions"].values())
    review = [d for d in decisions if d["status"] == "review"]
    excluded: set[str] = set()
    if EXCLUSIONS.exists():
        excluded = {
            c["book_id"]
            for c in json.loads(EXCLUSIONS.read_text(encoding="utf-8")).get("confirmed", [])
            if c.get("book_id")
        }

    # The audited safe set is every review record not explicitly withheld.
    approved = [d for d in review if d["file"] not in WITHHELD]
    state = load_state()
    state["withheld"] = {
        name: {"reason": reason, "title": next(
            ((d.get("best") or {}).get("title") for d in review if d["file"] == name), None)}
        for name, reason in WITHHELD.items()
    }
    save_state(state)

    print(f"manual-review records      : {len(review)}")
    print(f"approved for this run      : {len(approved)}")
    print(f"withheld (cannot be fixed by approval): {len(WITHHELD)}")
    if args.resume:
        approved = [d for d in approved if d["file"] not in state["applied"]]
    if args.limit:
        approved = approved[: args.limit]

    api_headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}
    stats = {"applied": 0, "failed": 0, "skipped": 0, "refused": 0}
    async with httpx.AsyncClient(timeout=90, headers=api_headers) as api:
        store = Store(api)
        for index, decision in enumerate(approved, 1):
            best = decision.get("best") or {}
            label = f"{decision['file'][-22:]:22s} -> {best.get('code')} {str(best.get('title'))[:40]}"
            if not args.apply:
                print(f"  [dry] {label}")
                continue
            try:
                outcome = await apply_one(store, api, decision, excluded)
            except Exception as exc:  # noqa: BLE001
                outcome = {"result": "failed", "reason": f"{type(exc).__name__}: {exc}"}
            bucket = outcome["result"]
            stats[bucket] = stats.get(bucket, 0) + 1
            entry = {
                "file": decision["file"],
                "book_id": best.get("book_id"),
                "code": best.get("code"),
                "isbn": best.get("isbn"),
                "title": best.get("title"),
                "author": best.get("author"),
                "approved_by_client": True,
                **outcome,
            }
            key = bucket if bucket in state else "failed"
            state[key][decision["file"]] = entry
            save_state(state)
            print(f"  [{index}/{len(approved)}] {bucket:8s} {label}  "
                  f"{str(outcome.get('reason') or '')[:36]}", flush=True)
            await asyncio.sleep(args.delay)

    save_state(state)
    if args.apply:
        print("\n--- result ---")
        for key, value in stats.items():
            print(f"{key:9s}: {value}")
    else:
        print(f"\n--apply not given: {len(approved)} covers were NOT uploaded or written.")
    print(f"state: {STATE}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--delay", type=float, default=0.3)
    raise SystemExit(asyncio.run(main(parser.parse_args())))

