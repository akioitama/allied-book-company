"""Phase 6 offline dry-run: 10 generated-placeholder records, no external requests.

Selects eligible records from the eligibility CSV + live books, then reports what
the NEW source-resolution logic would do. It does NOT call Amazon or Google and
does NOT invent candidate results.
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
from app.services.cover_import.strict import is_amazon_cover  # noqa: E402
from app.services.cover_import.targets import resolve_amazon_target  # noqa: E402
from app.services.cover_import.validate import isbn_checksum_ok  # noqa: E402

BASE = settings.supabase_url.rstrip("/")
KEY = settings.supabase_service_role_key
H = {"apikey": KEY, "Authorization": f"Bearer {KEY}"}
OUT = ROOT.parent / "docs" / "phase6-10-record-dryrun.csv"
LIMIT = 10

elig = list(csv.DictReader(
    (ROOT.parent / "docs" / "amazon-fallback-eligibility-phase2.csv").open(
        encoding="utf-8-sig", newline="")))
pool = [r for r in elig if r["decision"] == "auto_import" and r["batch_priority"] == "placeholder"]
pool.sort(key=lambda r: int(r["line"]))
print(f"auto_import placeholder pool: {len(pool)}")

# live books
ids = [r["book_id"] for r in pool if r.get("book_id")]
live: dict[str, dict] = {}
for i in range(0, len(ids), 100):
    chunk = ids[i:i + 100]
    got = httpx.get(f"{BASE}/rest/v1/books",
                    params={"select": "id,title,author,format,publish_year,isbn,isbn13,"
                                      "cover_image_url,cover_source,metadata",
                            "id": f"in.({','.join(chunk)})", "limit": "200"},
                    headers=H, timeout=60).json()
    for b in got:
        live[b["id"]] = b

selected, seen = [], set()
for r in pool:
    bid = (r["book_id"] or "").strip()
    isbn = (r["isbn"] or "").strip()
    if not bid or bid in seen or bid not in live:
        continue
    if not isbn or not isbn_checksum_ok(isbn):
        continue
    b = live[bid]
    if is_amazon_cover(b.get("cover_source")):
        continue
    seen.add(bid)
    selected.append((r, b))
    if len(selected) >= LIMIT:
        break

print(f"selected: {len(selected)}\n")

rows = []
for r, b in selected:
    isbn = r["isbn"]
    target = resolve_amazon_target(r.get("web_link"), isbn)
    rows.append({
        "line": r["line"],
        "code": r["code"],
        "isbn": isbn,
        "isbn_valid": isbn_checksum_ok(isbn),
        "title": b.get("title") or r.get("title"),
        "author": b.get("author") or r.get("author"),
        "publisher": r.get("publishers"),
        "year": b.get("publish_year") or r.get("year"),
        "binding": b.get("format") or r.get("binding"),
        "web_link": r.get("web_link") or "(empty)",
        "existing_cover_source": b.get("cover_source"),
        "amazon_domain_selected": target.domain or "(none)",
        "resolution_reason": target.reason,
        "resolution_error": target.error or "",
        "expected_amazon_requests": "1 search + up to 1 product page" if target.searchable else "0",
        "expected_google_fallback": (
            "yes - only if Amazon yields no usable candidate" if target.searchable
            else "yes - Amazon not attempted"
        ),
        "verification_tier_known": "unknown - not searched yet",
        "replacement_eligible": "conditional on Tier 1 + valid image",
    })

with OUT.open("w", encoding="utf-8", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)

print(f"{'CODE':<8}{'ISBN':<15}{'DOMAIN':<14}{'REASON':<32}{'COVER':<11}TIER")
print("-" * 100)
for x in rows:
    print(f"{x['code']:<8}{x['isbn']:<15}{x['amazon_domain_selected']:<14}"
          f"{x['resolution_reason']:<32}{x['existing_cover_source']:<11}{x['verification_tier_known']}")

print(f"\nwrote {OUT} ({OUT.stat().st_size} bytes)")
print(f"domains: {dict(Counter(x['amazon_domain_selected'] for x in rows))}")
print(f"reasons: {dict(Counter(x['resolution_reason'] for x in rows))}")
print("\nNOTE: no Amazon or Google request was made. No candidate results exist")
print("      for these rows, so no tier can be stated until a live run.")
