"""Offline tests for Phase A worker isolation.

    python -m scripts.test_worker_safety

Every test runs with `SUPABASE_URL` / `SUPABASE_SERVICE_ROLE_KEY` forced to
empty strings and `.env` loading disabled, so no test can reach production.
A recording fake replaces the cover-import manager, so any attempt to resume
jobs, start a watchdog or run a sync is *observed* rather than performed.
"""

from __future__ import annotations

import asyncio
import inspect
import os
import sys
from pathlib import Path
from typing import Any

# --- Hard isolation: do this BEFORE importing anything from app.core ---------
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["SUPABASE_URL"] = ""
os.environ["SUPABASE_SERVICE_ROLE_KEY"] = ""
for _flag in ("ENABLE_BACKGROUND_WORKERS", "ENABLE_JOB_RECOVERY",
              "ENABLE_JOB_WATCHDOG", "ENABLE_COVER_SYNC"):
    os.environ.pop(_flag, None)

from app.core.config import Settings  # noqa: E402

results: list[tuple[str, bool, str]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    results.append((label, bool(ok), detail))
    print(("  ok   " if ok else "  FAIL ") + label + (f"   [{detail}]" if detail and not ok else ""))


def make_settings(**over: Any) -> Settings:
    """Settings with NO .env file and no credentials — pure defaults."""
    base = {"supabase_url": "", "supabase_service_role_key": ""}
    base.update(over)
    return Settings(_env_file=None, **base)  # type: ignore[call-arg]


# ---------------------------------------------------------------------------
class FakeManager:
    """Records every call; never touches a database."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def resume_interrupted(self) -> list[str]:
        self.calls.append("resume_interrupted")
        return []

    async def watchdog_tick(self) -> None:
        self.calls.append("watchdog_tick")

    async def shutdown(self) -> None:
        self.calls.append("shutdown")


class FakeLease:
    instances: list["FakeLease"] = []

    def __init__(self, name: str, owner: str, ttl: float) -> None:
        self.name, self.owner, self.ttl = name, owner, ttl
        self.acquired = False
        self.released = False
        FakeLease.instances.append(self)

    async def acquire(self) -> None:
        self.acquired = True

    async def release(self) -> None:
        self.released = True


class RefusingLease:
    """A lease already held by another process — acquire always fails."""

    def __init__(self, name: str, owner: str, ttl: float) -> None:
        self.name, self.owner, self.ttl = name, owner, ttl

    async def acquire(self) -> None:
        from app.worker import LeaseUnavailable

        raise LeaseUnavailable("another process already holds the lease")

    async def release(self) -> None:
        pass



# ---------------------------------------------------------------------------
# Test A — importing main.py does not start anything
# ---------------------------------------------------------------------------
def test_a_import_safety() -> None:
    print("\nTest A — importing main.py")
    import app.main as main_mod

    lifespan_src = inspect.getsource(main_mod.lifespan)
    check("lifespan never calls resume_interrupted",
          "resume_interrupted" not in lifespan_src)
    check("lifespan never creates the watchdog",
          "_cover_import_watchdog" not in lifespan_src)
    check("lifespan never starts run_sync_forever",
          "run_sync_forever" not in lifespan_src)
    check("lifespan never calls manager.shutdown()", ".shutdown()" not in lifespan_src)

    module_src = inspect.getsource(main_mod)
    check("main.py does not import run_sync_forever", "run_sync_forever" not in module_src)
    check("no cover_sync_enabled reference remains", "cover_sync_enabled" not in module_src)
    check("no create_task in main.py", "create_task" not in module_src)


# ---------------------------------------------------------------------------
# Test B — the API lifespan starts and stops without workers
# ---------------------------------------------------------------------------
def test_b_api_lifespan() -> None:
    print("\nTest B — FastAPI lifespan start/stop")
    from fastapi.testclient import TestClient

    import app.main as main_mod
    from app.routers import cover_import as cover_router

    fake = FakeManager()
    original_init = cover_router.init_manager
    cover_router.init_manager = lambda: fake  # type: ignore[assignment]
    try:
        with TestClient(main_mod.app) as client:
            r = client.get("/health")
            check("/health still reachable", r.status_code == 200, str(r.status_code))
    finally:
        cover_router.init_manager = original_init  # type: ignore[assignment]

    check("resume_interrupted NOT called on startup",
          "resume_interrupted" not in fake.calls, str(fake.calls))
    check("watchdog NOT started", "watchdog_tick" not in fake.calls, str(fake.calls))
    check("manager.shutdown() NOT called on API shutdown",
          "shutdown" not in fake.calls, str(fake.calls))


# ---------------------------------------------------------------------------
# Test C — default configuration disables everything
# ---------------------------------------------------------------------------
def test_c_default_config() -> None:
    print("\nTest C — default configuration")
    from app.worker import resolve_plan

    s = make_settings()
    check("enable_background_workers defaults False", s.enable_background_workers is False)
    check("enable_job_recovery defaults False", s.enable_job_recovery is False)
    check("enable_job_watchdog defaults False", s.enable_job_watchdog is False)
    check("enable_cover_sync defaults False", s.enable_cover_sync is False)

    plan = resolve_plan(s)
    check("no worker enabled by default", not plan.any_enabled, str(plan.enabled))
    check("all roles blocked with a reason",
          set(plan.blocked) == {"recovery", "watchdog", "sync"}, str(plan.blocked))

    # Even WITH credentials, defaults must stay off.
    plan2 = resolve_plan(make_settings(supabase_url="https://example.supabase.co",
                                       supabase_service_role_key="sb_not_a_real_key"))
    check("credentials alone do not enable workers",
          not plan2.any_enabled, str(plan2.enabled))



# ---------------------------------------------------------------------------
# Test D — explicit worker execution starts only what was asked for
# ---------------------------------------------------------------------------
def test_d_explicit_worker() -> None:
    print("\nTest D — explicit worker execution")
    import app.services.cover_pipeline as pipe
    import app.worker as worker_mod
    from app.routers import cover_import as cover_router

    FakeLease.instances = []
    old_settings = worker_mod.settings
    old_init = cover_router.init_manager
    old_sync = pipe.run_sync_forever
    started: list[str] = []

    async def fake_sync(stop) -> None:
        started.append("run_sync_forever")
        await stop.wait()

    try:
        worker_mod.settings = make_settings(
            supabase_url="https://example.supabase.co",
            supabase_service_role_key="sb_not_a_real_key",
            enable_background_workers=True,
            enable_cover_sync=True,
        )
        fake = FakeManager()
        cover_router.init_manager = lambda: fake  # type: ignore[assignment]
        pipe.run_sync_forever = fake_sync  # type: ignore[assignment]

        plan = worker_mod.resolve_plan()
        check("only sync enabled", plan.enabled == ["sync"], str(plan.enabled))

        async def go():
            running = await worker_mod.run_plan(
                plan, owner="test", lease_factory=FakeLease)
            await asyncio.sleep(0)
            await running.stop_all()
            return running

        running = asyncio.run(go())
        check("sync task started", started == ["run_sync_forever"], str(started))
        check("manager NOT created for sync-only", fake.calls == [], str(fake.calls))
        check("exactly one lease taken", len(FakeLease.instances) == 1,
              str(len(FakeLease.instances)))
        check("lease named background-worker",
              bool(FakeLease.instances) and FakeLease.instances[0].name == "background-worker")
        check("lease released on shutdown",
              bool(FakeLease.instances) and FakeLease.instances[0].released)
        check("one task tracked", len(running.tasks) == 1, str(len(running.tasks)))
    finally:
        worker_mod.settings = old_settings
        cover_router.init_manager = old_init  # type: ignore[assignment]
        pipe.run_sync_forever = old_sync  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Test E — recovery is never implicit
# ---------------------------------------------------------------------------
def test_e_recovery_control() -> None:
    print("\nTest E — recovery control")
    from app.routers import cover_import as cover_router
    import app.worker as worker_mod

    old_settings = worker_mod.settings
    old_init = cover_router.init_manager
    creds = dict(supabase_url="https://example.supabase.co",
                 supabase_service_role_key="sb_not_a_real_key")
    try:
        # recovery flag on but MASTER off -> must not run
        worker_mod.settings = make_settings(
            enable_background_workers=False, enable_job_recovery=True, **creds)
        plan = worker_mod.resolve_plan()
        check("recovery blocked when master switch is off",
              "recovery" not in plan.enabled, str(plan.enabled))
        check("blocked reason mentions the master switch",
              "ENABLE_BACKGROUND_WORKERS" in plan.blocked.get("recovery", ""),
              plan.blocked.get("recovery", ""))

        # recovery enabled properly -> runs exactly once
        worker_mod.settings = make_settings(
            enable_background_workers=True, enable_job_recovery=True, **creds)
        fake = FakeManager()
        cover_router.init_manager = lambda: fake  # type: ignore[assignment]
        plan = worker_mod.resolve_plan()
        check("recovery enabled when master + flag on", "recovery" in plan.enabled)

        async def go():
            running = await worker_mod.run_plan(
                plan, owner="test", lease_factory=FakeLease)
            await running.stop_all()

        asyncio.run(go())
        check("resume_interrupted called exactly once",
              fake.calls.count("resume_interrupted") == 1, str(fake.calls))
        check("watchdog NOT started (not requested)",
              "watchdog_tick" not in fake.calls, str(fake.calls))

        # no credentials -> blocked even with every flag on
        worker_mod.settings = make_settings(
            enable_background_workers=True, enable_job_recovery=True,
            enable_job_watchdog=True, enable_cover_sync=True)
        plan = worker_mod.resolve_plan()
        check("no credentials blocks everything", not plan.any_enabled, str(plan.enabled))
        check("blocked reason mentions credentials",
              "SERVICE_ROLE" in plan.blocked.get("recovery", ""),
              plan.blocked.get("recovery", ""))
    finally:
        worker_mod.settings = old_settings
        cover_router.init_manager = old_init  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Test F — duplicate workers are refused, and shutdown is clean
# ---------------------------------------------------------------------------
def test_f_duplicates_and_shutdown() -> None:
    print("\nTest F — duplicate workers and clean shutdown")
    import app.worker as worker_mod
    from app.routers import cover_import as cover_router

    FakeLease.instances = []
    old_settings = worker_mod.settings
    old_init = cover_router.init_manager
    try:
        worker_mod.settings = make_settings(
            supabase_url="https://example.supabase.co",
            supabase_service_role_key="sb_not_a_real_key",
            enable_background_workers=True,
            enable_job_recovery=True,
        )
        fake = FakeManager()
        cover_router.init_manager = lambda: fake  # type: ignore[assignment]
        plan = worker_mod.resolve_plan()

        async def go():
            running = await worker_mod.run_plan(plan, owner="second",
                                                lease_factory=RefusingLease)
            await running.stop_all()
            return running

        refused = asyncio.run(go())
        check("refused worker starts no tasks", refused.tasks == [], str(len(refused.tasks)))
        check("refused worker performs no recovery", fake.calls == [], str(fake.calls))

        FakeLease.instances = []
        fake2 = FakeManager()
        cover_router.init_manager = lambda: fake2  # type: ignore[assignment]

        async def go2():
            running = await worker_mod.run_plan(plan, owner="first",
                                                lease_factory=FakeLease)
            await running.stop_all()
            return running

        running = asyncio.run(go2())
        check("shutdown left no pending tasks",
              all(t.done() for t in running.tasks), str(running.tasks))
        check("lease released", bool(FakeLease.instances) and FakeLease.instances[0].released)
        check("manager.shutdown called on worker stop",
              "shutdown" in fake2.calls, str(fake2.calls))
    finally:
        worker_mod.settings = old_settings
        cover_router.init_manager = old_init  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Test G — regression: routes and job functionality intact
# ---------------------------------------------------------------------------
def test_g_regression() -> None:
    print("\nTest G — regression")
    import app.main as main_mod

    paths = {r.path for r in main_mod.app.routes}
    # These routers expose only child routes ("/cart/checkout-session"), so a
    # bare "/cart" does not exist — match on the mount prefix instead.
    for prefix in ("/health", "/books", "/categories", "/cart", "/orders",
                   "/memberships", "/webhooks", "/admin"):
        hits = sorted(p for p in paths if p == prefix or p.startswith(prefix + "/")
                      or p.startswith(prefix + "?"))
        check(f"route {prefix} present", bool(hits), "none")

    # The cover-import dashboard endpoints still exist (job functionality kept).
    cover_paths = [p for p in paths if "cover" in p or "/jobs" in p]
    check("cover-import job endpoints still registered", bool(cover_paths),
          str(len(cover_paths)))

    import app.worker as worker_mod
    check("worker exposes recovery", hasattr(worker_mod, "_recover_once"))
    check("worker exposes watchdog", hasattr(worker_mod, "_watchdog_loop"))
    check("worker exposes run_plan", hasattr(worker_mod, "run_plan"))
    check("worker CLI main present", hasattr(worker_mod, "main"))

    from app.services.cover_import.jobs import JobManager
    check("resume_interrupted still exists on JobManager",
          hasattr(JobManager, "resume_interrupted"))
    check("watchdog_tick still exists on JobManager",
          hasattr(JobManager, "watchdog_tick"))


def main() -> int:
    test_a_import_safety()
    test_b_api_lifespan()
    test_c_default_config()
    test_d_explicit_worker()
    test_e_recovery_control()
    test_f_duplicates_and_shutdown()
    test_g_regression()

    failed = [(l, d) for l, ok, d in results if not ok]
    print("\n" + "=" * 70)
    print(f"{len(results) - len(failed)} passed · {len(failed)} failed · {len(results)} checks")
    for label, detail in failed:
        print(f"  FAIL  {label}   [{detail}]")
    print("=" * 70)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
