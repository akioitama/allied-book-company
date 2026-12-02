"""Static + live validation of migration 012. Writes NOTHING.

The Docker daemon is unavailable locally, so the migration cannot be executed
against a throwaway Postgres. Instead this script proves, by reading the live
database, that every assumption the migration makes is true — and parses the
SQL for the properties that matter (statement order, guarded DDL, no destructive
statements).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.core.config import settings  # noqa: E402

BASE = settings.supabase_url.rstrip("/")
KEY = settings.supabase_service_role_key
H = {"apikey": KEY, "Authorization": f"Bearer {KEY}"}
SQL = ROOT.parent / "supabase" / "migrations" / "012_fix_book_categories_defaults.sql"

results: list[tuple[str, bool, str]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    results.append((label, bool(ok), detail))
    print(("  ok   " if ok else "  FAIL ") + label + (f"   [{detail}]" if detail and not ok else ""))


src = SQL.read_text(encoding="utf-8")

# Strip comments so the parser only sees executable SQL.
exec_sql = re.sub(r"--[^\n]*", "", src)
lower = exec_sql.lower()

print("=== A. destructive statements ===")
for stmt in ("drop table", "drop column", "drop constraint", "drop index",
             "truncate", "delete from", "drop schema", "alter table public.books",
             "alter table public.categories", "create table", "drop policy"):
    check(f"no '{stmt}'", stmt not in lower,
          "found: " + stmt)

print("\n=== B. writes are limited to the two bookkeeping columns ===")
updates = re.findall(r"update\s+public\.book_categories\s+set\s+(.*?)\s+where\s+(.*?);",
                     exec_sql, re.S | re.I)
check("exactly 2 UPDATE statements", len(updates) == 2, str(len(updates)))
for set_clause, where_clause in updates:
    col = set_clause.split("=")[0].strip().lower()
    check(f"UPDATE touches only {col}", col in ("id", "created_at"), col)
    check(f"UPDATE {col} guarded by WHERE {col} is null",
          where_clause.strip().lower() == f"{col} is null", where_clause.strip())

print("\n=== C. DDL is guarded / idempotent ===")
check("both column defaults set inside a DO block",
      exec_sql.lower().count("alter column id set default") == 1
      and exec_sql.lower().count("alter column created_at set default") == 1)
check("default-setting is guarded by information_schema",
      "information_schema.columns" in lower)
check("2 DO blocks", lower.count("do $$") == 2, str(lower.count("do $$")))
check("NOT NULL applied AFTER the backfill",
      lower.index("alter table public.book_categories alter column id set not null")
      > lower.index("set id = gen_random_uuid()"))
check("NOT NULL applied AFTER the backfill (created_at)",
      lower.index("alter column created_at set not null")
      > lower.index("set created_at = now()"))
check("unique index uses if not exists",
      "create unique index if not exists book_categories_book_category_key" in lower)
check("lookup indexes use if not exists", lower.count("create index if not exists") == 2)

print("\n=== D. primary key untouched ===")
check("no drop/add of a primary key",
      "drop constraint" not in lower and "add constraint" not in lower
      and "primary key" not in lower)

print("\n=== E. RLS untouched ===")
for kw in ("enable row level security", "disable row level security",
           "create policy", "drop policy", "grant ", "revoke "):
    check(f"no '{kw.strip()}'", kw not in lower, kw)

# ---------------------------------------------------------------------------
print("\n=== F. live database: post-migration-012 state ===")
spec = httpx.get(f"{BASE}/rest/v1/", headers=H, timeout=60).json()
bc = spec["definitions"]["book_categories"]["properties"]
books = spec["definitions"]["books"]["properties"]

check("id column is uuid", bc["id"].get("format") == "uuid", str(bc["id"]))
check("created_at is timestamptz",
      bc["created_at"].get("format") == "timestamp with time zone", str(bc["created_at"]))
# After 012 these defaults MUST be present. (Before 012 they were absent — the
# fact that these now pass is direct evidence the migration was applied.)
check("id HAS its UUID default", bc["id"].get("default") == "gen_random_uuid()",
      str(bc["id"]))
check("created_at HAS its timestamp default", bc["created_at"].get("default") == "now()",
      str(bc["created_at"]))
check("id is NOT the primary key", "Primary Key" not in bc["id"].get("description", ""),
      str(bc["id"].get("description")))
check("book_id is part of the composite PK",
      "Primary Key" in bc["book_id"].get("description", ""))
check("category_id is part of the composite PK",
      "Primary Key" in bc["category_id"].get("description", ""))

def count(table: str, select: str, flt: str | None = None) -> int | None:
    p = {"select": select}
    if flt:
        p["or"] = f"({flt})"
    r = httpx.request("GET", f"{BASE}/rest/v1/{table}", params=p,
                      headers={**H, "Prefer": "count=exact", "Range-Unit": "items",
                               "Range": "0-0"}, timeout=60)
    cr = r.headers.get("content-range", "")
    return int(cr.split("/")[-1]) if "/" in cr else None

nulls_id = count("book_categories", "id", "id.is.null")
nulls_ca = count("book_categories", "created_at", "created_at.is.null")
total = count("book_categories", "book_id")
print(f"\n  live NULLs: id={nulls_id}, created_at={nulls_ca}, total rows={total}")
check("no NULL ids remain", nulls_id == 0, str(nulls_id))
check("no NULL created_at remain", nulls_ca == 0, str(nulls_ca))
check("every row is backfilled", total is not None and total >= 6936, str(total))

failed = [(l, d) for l, ok, d in results if not ok]
print("\n" + "=" * 70)
print(f"{len(results) - len(failed)} passed · {len(failed)} failed · {len(results)} checks")
for label, detail in failed:
    print(f"  FAIL  {label}   [{detail}]")
print("=" * 70)
sys.exit(1 if failed else 0)
