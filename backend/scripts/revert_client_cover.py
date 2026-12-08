"""Revert one client cover back to the cover it replaced (safety tool).

    cd backend
    .venv\\Scripts\\python.exe -m scripts.revert_client_cover J3131 [--apply]

Used when a cover that was already applied must be withdrawn (for example a
book flagged for manual review). It restores exactly `cover_image_url`,
`cover_source` and `cover_checked_at` from the snapshot the validation plan
recorded, and only if the book still holds the URL this task wrote — a cover
someone changed in the meantime is never overwritten.

The uploaded object is **not** deleted: the bucket keeps every file, exactly as
the cover-import feature does.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.services.cover_import.store import Store, now_iso

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "docs" / ".client-cover-apply-state.json"
PLAN = ROOT / "docs" / ".client-cover-plan.json"


async def main(code: str, apply: bool) -> int:
    state = json.loads(STATE.read_text(encoding="utf-8"))
    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    entry = state.get("applied", {}).get(code.upper())
    if not entry:
        print(f"{code}: not in the applied list")
        return 2
    plan_row = next((r for r in plan["rows"] if r["code"] == code.upper()), {})
    previous_url = plan_row.get("previous_cover_url")
    previous_source = plan_row.get("previous_cover_source")
    print(f"book      : {entry['book_id']}  {entry['title'][:60]}")
    print(f"current   : {entry.get('cover_url')}")
    print(f"restore to: {previous_url}  (source {previous_source})")

    api_headers = {"User-Agent": "AlliedBookCoCoverUpdate/1.0 (backend script)"}
    async with httpx.AsyncClient(timeout=60, headers=api_headers) as api:
        store = Store(api)
        live = await store.get_live_cover(entry["book_id"])
        if (live or {}).get("cover_image_url") != entry.get("cover_url"):
            print("REFUSED: the book no longer holds the cover this task wrote — nothing changed")
            return 1
        if not apply:
            print("\n--apply not given: nothing written.")
            return 0
        updated = await store.update_cover_if_unchanged(
            entry["book_id"],
            url=previous_url or "",
            source=previous_source or "",
            expected_cover_url=entry.get("cover_url"),
        )
        if not updated:
            print("REFUSED: the cover changed at write time — nothing changed")
            return 1
        check = await store.get_live_cover(entry["book_id"])
        print(f"restored  : {(check or {}).get('cover_image_url')}")
        print(f"source    : {(check or {}).get('cover_source')}")

    state["applied"].pop(code.upper(), None)
    state.setdefault("reverted", {})[code.upper()] = {
        **entry,
        "reverted_at": now_iso(),
        "restored_url": previous_url,
        "restored_source": previous_source,
    }
    STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"state updated: {STATE}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("code")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.code, args.apply)))
