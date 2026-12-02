"""DRY RUN: re-verify job 9e91d516's 300 stored candidates with the REAL gate.

Uses the actual stored stock metadata + candidate metadata from the job items
and calls `strict_verify` directly. Writes a new analysis CSV; it never touches
the job, the books table, or any cover.

    python -m scripts.dryrun_phase2
"""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.core.config import settings  # noqa: E402
from app.services.cover_import.matching import InventoryBook, ProductListing  # noqa: E402
from app.services.cover_import.strict import (  # noqa: E402
    TIER_AUTO,
    TIER_REJECT,
    TIER_REVIEW,
    is_amazon_cover,
    strict_verify,
)

BASE = settings.supabase_url.rstrip("/")
KEY = settings.supabase_service_role_key
H = {"apikey": KEY, "Authorization": f"Bearer {KEY}"}
JOB = "9e91d516-b047-4096-858e-cf960f6def22"
OUT = ROOT.parent / "docs" / "batch-2026-11-29-dryrun-phase2.csv"

TIER_NAME = {TIER_AUTO: "Tier 1 (auto)", TIER_REVIEW: "Tier 2 (review)", TIER_REJECT: "Tier 3 (reject)"}


def fetch_items() -> list[dict]:
    out, off = [], 0
    while True:
        page = httpx.get(f"{BASE}/rest/v1/amazon_isbn_items",
                         params={"select": "*", "job_id": f"eq.{JOB}",
                                 "order": "line_number.asc", "limit": "1000", "offset": str(off)},
                         headers=H, timeout=120).json()
        out += page
        off += len(page)
        if len(page) < 1000:
            return out


items = fetch_items()
print(f"items loaded: {len(items)}\n")

rows = []
tiers = Counter()
for it in items:
    has_candidate = bool(it.get("product_title") or it.get("product_isbn"))
    prev_source = (it.get("previous_cover_source") or "").strip()
    protected = is_amazon_cover(prev_source)
    image_url = it.get("product_image_url") or ""

    if not has_candidate:
        tier, tier_reason, checks, pub = None, "no candidate stored", {}, ""
    else:
        book = InventoryBook(
            title=it.get("title") or "",
            author=it.get("author") or "",
            publishers=it.get("publishers") or "",
            year=str(it.get("year") or ""),
            binding=it.get("binding") or "",
            isbn=it.get("isbn") or "",
        )
        product = ProductListing(
            title=it.get("product_title") or "",
            author=it.get("product_author") or "",
            publisher=it.get("product_publisher") or "",
            year=it.get("product_year") or "",
            binding=it.get("product_binding") or "",
            isbn13=it.get("product_isbn") or "",
            isbn10="",
        )
        r = strict_verify(book, product)
        tier, tier_reason, checks, pub = r.tier, r.tier_reason, r.checks, r.publisher_kind

    # Eligibility for an actual automatic replacement.
    eligible = bool(tier == TIER_AUTO and image_url and not protected)
    blocked_why = ""
    if tier == TIER_AUTO:
        if protected:
            blocked_why = "protected amazon-isbn cover"
        elif not image_url:
            blocked_why = "no image URL stored"

    tiers[tier] += 1
    rows.append({
        "line": it["line_number"],
        "code": it["code"],
        "isbn": it["isbn"],
        "stock_title": it.get("title"),
        "stock_publisher": it.get("publishers"),
        "existing_cover_source": prev_source,
        "candidate_present": "yes" if has_candidate else "no",
        "candidate_title": it.get("product_title"),
        "candidate_publisher": it.get("product_publisher"),
        "candidate_isbn": it.get("product_isbn"),
        "candidate_binding": it.get("product_binding"),
        "candidate_image_url": image_url,
        "match_via": it.get("match_via"),
        "publisher_relation": pub,
        "isbn_check": checks.get("isbn", ""),
        "title_check": checks.get("title_exact", ""),
        "author_check": checks.get("author", ""),
        "year_check": checks.get("year", ""),
        "binding_check": checks.get("binding", ""),
        "tier": TIER_NAME.get(tier, "no candidate") if tier else "no candidate",
        "tier_reason": tier_reason,
        "protected_amazon_cover": "yes" if protected else "no",
        "has_image": "yes" if image_url else "no",
        "eligible_for_auto_replace": "yes" if eligible else "no",
        "blocked_by": blocked_why,
    })

OUT.parent.mkdir(parents=True, exist_ok=True)
with OUT.open("w", encoding="utf-8", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)

print("=" * 74)
print("DRY RUN — improved gate applied to the 300 stored candidates")
print("=" * 74)
print(f"  Tier 1 (auto eligible by verification) : {tiers[TIER_AUTO]:>3}")
print(f"  Tier 2 (manual review)                 : {tiers[TIER_REVIEW]:>3}")
print(f"  Tier 3 (reject)                        : {tiers[TIER_REJECT]:>3}")
print(f"  no candidate stored                    : {tiers[None]:>3}")
print(f"  ---- total                             : {sum(tiers.values()):>3}")

t1 = [r for r in rows if r["tier"].startswith("Tier 1")]
print(f"\n  of the {len(t1)} Tier-1 rows:")
print(f"    holding an amazon-isbn cover (protected) : {sum(1 for r in t1 if r['protected_amazon_cover'] == 'yes')}")
print(f"    with a stored image URL                   : {sum(1 for r in t1 if r['has_image'] == 'yes')}")
print(f"    ELIGIBLE for automatic replacement        : {sum(1 for r in t1 if r['eligible_for_auto_replace'] == 'yes')}")
print(f"\n  publisher relationships: {dict(Counter(r['publisher_relation'] for r in rows if r['publisher_relation']))}")
print(f"\nwrote {OUT}")
