"""List the imported books that still have no verified cover (READ-ONLY)."""

from __future__ import annotations

import csv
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
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}

    rows: list[dict] = []
    for page in range(0, 10):
        batch = (
            client.table("books")
            .select("id,isbn,title,author,metadata,cover_image_url")
            .eq("metadata->>source", "stock-csv-import")
            .is_("cover_image_url", "null")
            .order("id")
            .range(page * 1000, page * 1000 + 999)
            .execute()
            .data
        )
        rows.extend(batch)
        if len(batch) < 1000:
            break

    out = DOCS / "book-cover-recovery-unresolved.csv"
    with out.open("w", encoding="utf-8", newline="") as handle:
        w = csv.writer(handle)
        w.writerow(["book_id", "isbn", "title", "author", "publisher", "code",
                    "last_status", "last_detail"])
        for b in sorted(rows, key=lambda x: (x.get("isbn") or "")):
            meta = b.get("metadata") or {}
            rec = state.get(b["id"], {})
            w.writerow([
                b["id"], b.get("isbn") or "", b.get("title") or "",
                b.get("author") or "", meta.get("publisher") or "",
                meta.get("code") or "", rec.get("status", "not_attempted"),
                rec.get("detail", ""),
            ])

    print(f"books without a cover: {len(rows)}")
    print(f"written: {out}")


if __name__ == "__main__":
    main()
