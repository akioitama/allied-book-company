"""Supabase client compatibility tests (Phase B).

    python -m scripts.test_supabase_client_compat

Two layers:
  * OFFLINE — client construction with a fake sb_secret key, the pydantic/pyjwt
    versions the app depends on, and the query-builder surface the code uses.
    Must pass with no network.
  * LIVE (opt-in) — one read-only query through the real client against the
    real project. Needs SUPABASE_URL + a real key; otherwise it is reported as
    SKIPPED, never as a pass.

Never writes. Never prints a key.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

results: list[tuple[str, bool, str]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    results.append((label, bool(ok), detail))
    print(("  ok     " if ok else "  FAIL   ") + label + (f"   [{detail}]" if detail and not ok else ""))


def skip(label: str, why: str) -> None:
    print(f"  SKIP   {label}   [{why}]")


# ---------------------------------------------------------------------------
print("=== 1. installed versions ===")
import pydantic  # noqa: E402
import jwt  # noqa: E402  (PyJWT's import name is `jwt`)
import supabase  # noqa: E402
from importlib.metadata import version  # noqa: E402

pyjwt_version = version("PyJWT")

sb_version = version("supabase")
check("supabase pinned to 2.32.0", sb_version == "2.32.0", sb_version)
check("python is 3.10-compatible runtime", sys.version_info >= (3, 9),
      ".".join(map(str, sys.version_info[:2])))
check("pydantic >= 2.11.7 (required by realtime/storage3)",
      tuple(map(int, pydantic.VERSION.split(".")[:2])) >= (2, 11), pydantic.VERSION)
check("pyjwt >= 2.12 (required by supabase-auth)",
      tuple(map(int, pyjwt_version.split(".")[:2])) >= (2, 12), pyjwt_version)
print(f"  info   sub-packages: postgrest={version('postgrest')} "
      f"realtime={version('realtime')} storage3={version('storage3')} "
      f"supabase-auth={version('supabase-auth')}")

# ---------------------------------------------------------------------------
print("\n=== 2. sb_secret key must NOT be rejected at construction ===")
# A syntactically real but non-existent key: construction must succeed offline
# because no request is made. This is the regression that broke 2.11.0.
fake_key = "sb_secret_" + "x" * 32
check("fake key is new-format", fake_key.startswith("sb_secret_"))
check("fake key is NOT JWT-shaped", fake_key.count(".") != 2)
try:
    client = supabase.create_client("https://example.supabase.co", fake_key)
    check("create_client accepts an sb_secret_ key", True)
except Exception as exc:  # noqa: BLE001
    check("create_client accepts an sb_secret_ key", False, f"{type(exc).__name__}: {exc}")

# ---------------------------------------------------------------------------
print("\n=== 3. query-builder surface the app actually uses ===")
# postgrest 2.x: filters live on the *select* builder, not on the table handle.
FILTER_METHODS = ("select", "eq", "in_", "limit", "order", "execute")
WRITE_METHODS = ("insert", "upsert", "update", "delete")
try:
    c = supabase.create_client("https://example.supabase.co", fake_key)
    t = c.table("books")

    select_builder = t.select("id,slug")
    for method in FILTER_METHODS:
        check(f"select builder has .{method}()", hasattr(select_builder, method))

    for method in WRITE_METHODS:
        check(f"table handle has .{method}()", hasattr(t, method))

    check(".rpc() exists", hasattr(c, "rpc"))
    # Writes get their own builder; .execute() lives there, not on the table.
    row = {"id": "00000000-0000-0000-0000-000000000000"}
    write_builders = {
        "insert": lambda: t.insert(row),
        "upsert": lambda: t.upsert(row),
        "update": lambda: t.update(row),
        "delete": lambda: t.delete(),
    }
    for name, make in write_builders.items():
        try:
            wb = make()
            check(f"write builder ({name}) exposes .execute()",
                  hasattr(wb, "execute"))
        except Exception as exc:  # noqa: BLE001
            check(f"write builder ({name}) exposes .execute()", False,
                  f"{type(exc).__name__}: {exc}")

    # Chaining must not raise before .execute() (no request is made).
    try:
        q = c.table("books").select("id,slug").eq("slug", "x").limit(1)
        check("select().eq().limit() chains", q is not None)
        q2 = c.table("categories").select("id").in_("slug", ["a", "b"]).order("name")
        check("select().in_().order() chains", q2 is not None)
        q3 = c.table("books").select("id").in_(
            "category_id", ["00000000-0000-0000-0000-000000000000"])
        check("in_() accepts a uuid list", q3 is not None)
        q4 = c.table("categories").select("id").order("name", desc=True).limit(2)
        check("order(desc=True) chains", q4 is not None)
    except Exception as exc:  # noqa: BLE001
        check("builder chaining raises nothing", False, f"{type(exc).__name__}: {exc}")
except Exception as exc:  # noqa: BLE001
    check("client usable for builder inspection", False, f"{type(exc).__name__}: {exc}")

# ---------------------------------------------------------------------------
print("\n=== 4. the old blocker is gone (source-level guard) ===")
import inspect  # noqa: E402

src = inspect.getsource(supabase.client if hasattr(supabase, "client")
                        else supabase._sync.client)
check("no JWT-shape regex on the key", 'Invalid API key' not in src)
check("URL validation still present", 'Invalid URL' in src)

# ---------------------------------------------------------------------------
print("\n=== 5. LIVE read-only connectivity (opt-in) ===")
from app.core.config import settings  # noqa: E402

live = bool(settings.supabase_url and settings.supabase_service_role_key)
if not live:
    skip("live read-only query", "no credentials configured")
else:
    try:
        live_client = supabase.create_client(settings.supabase_url,
                                             settings.supabase_service_role_key)
        res = live_client.table("books").select("id").limit(1).execute()
        check("real client connects and reads", isinstance(res.data, list),
              str(type(res.data)))
        check("read returned a row", len(res.data or []) == 1, str(len(res.data or [])))
    except Exception as exc:  # noqa: BLE001
        check("real client connects and reads", False, f"{type(exc).__name__}: {exc}")

failed = [(l, d) for l, ok, d in results if not ok]
print("\n" + "=" * 70)
print(f"{len(results) - len(failed)} passed · {len(failed)} failed · {len(results)} checks")
for label, detail in failed:
    print(f"  FAIL  {label}   [{detail}]")
print("=" * 70)
sys.exit(1 if failed else 0)
