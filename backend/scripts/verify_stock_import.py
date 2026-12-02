"""Verify what the stock import actually wrote (READ-ONLY)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings
from supabase import create_client


def main() -> None:
    c = create_client(settings.supabase_url, settings.supabase_service_role_key)
    total = c.table("books").select("id", count="exact").limit(1).execute().count
    print(f"books total: {total}")

    rows = (
        c.table("books")
        .select("slug,title,isbn,price_cents,stock,subject,sub_subject,"
                "format,publish_year,cover_image_url,category_id,metadata")
        .eq("metadata->>source", "stock-csv-import")
        .execute()
        .data
    )
    print(f"imported rows: {len(rows)}")
    with_cover = sum(1 for r in rows if r.get("cover_image_url"))
    print(f"with cover: {with_cover}   without: {len(rows) - with_cover}")
    print(f"with category_id: {sum(1 for r in rows if r.get('category_id'))}")

    for b in rows[:8]:
        print(
            f"  {b['isbn']} | {b['price_cents']:>9} | stock={b['stock']} | "
            f"{(b['subject'] or '')[:24]:24s} | {(b['sub_subject'] or '')[:20]:20s} | "
            f"{b['format']} | {b['publish_year']} | cover="
            f"{'Y' if b['cover_image_url'] else 'N'}"
        )


if __name__ == "__main__":
    main()
