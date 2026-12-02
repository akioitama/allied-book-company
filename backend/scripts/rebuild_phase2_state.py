"""Rebuild the Phase-2 cache from production truth (READ-ONLY against books).

The phase-2 state file is only a cache; this reconstructs it so a re-run never
re-queries books that already have a cover and never loses the record of what
was attempted.

    .venv\\Scripts\\python.exe -m scripts.rebuild_phase2_state
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402

DOCS = Path(__file__).resolve().parents[2] / "docs"
STATE = DOCS / ".phase2-openlibrary-state.json"


def main() -> None:
    from supabase import create_client

    client = create_client(settings.supabase_url, settings.supabase_service_role_key)

    rows: list[dict] = []
    for page in range(0, 10):
        batch = (
            client.table("books")
            .select("id,isbn,title,cover_image_url,cover_source,metadata")
            .eq("metadata->>source", "stock-csv-import")
            .order("id")
            .range(page * 1000, page * 1000 + 999)
            .execute()
            .data
        )
        rows.extend(batch)
        if len(batch) < 1000:
            break

    existing = {}
    if STATE.exists():
        try:
            existing = json.loads(STATE.read_text(encoding="utf-8"))
        except ValueError:
            existing = {}

    rebuilt: dict[str, dict] = {}
    for b in rows:
        has_cover = bool(b.get("cover_image_url"))
        prior = existing.get(b["id"])
        if has_cover:
            rebuilt[b["id"]] = {
                "isbn": b.get("isbn") or "",
                "title": b.get("title") or "",
                "status": "saved",
                "detail": b.get("cover_source") or "has cover",
            }
        elif prior and prior.get("status") not in ("error", "bad_image"):
            rebuilt[b["id"]] = prior          # preserve a genuine "not found"
        # else: leave out -> will be attempted next run

    STATE.write_text(json.dumps(rebuilt, indent=1, ensure_ascii=False), encoding="utf-8")

    with_cover = sum(1 for b in rows if b.get("cover_image_url"))
    print(f"imported books:         {len(rows)}")
    print(f"with cover (saved):     {with_cover}")
    print(f"state entries written:  {len(rebuilt)}")
    print(f"still to attempt:       {len(rows) - len(rebuilt)}")


if __name__ == "__main__":
    main()
