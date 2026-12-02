"""Background workers: explicitly started, never implied by the API.

    python -m app.worker                  # run the enabled workers (blocks)
    python -m app.worker --recover-only   # resume interrupted jobs, then exit
    python -m app.worker --check          # print the plan and exit (no writes)

WHY THIS EXISTS
---------------
Starting the FastAPI app must never write to the database. Before this module
the app's `lifespan` called `manager.resume_interrupted()`, started a
three-minute watchdog, and launched `run_sync_forever()` on every boot — so a
developer's laptop, a staging deploy or a second instance would resume
production jobs and rewrite cover data. Those are now reachable only from
here, and only when the matching `ENABLE_*` setting is on.

WHAT COUNTS AS A WORKER
-----------------------
    recovery  resume jobs left running/interrupted      ENABLE_JOB_RECOVERY
    watchdog  re-attach a bulk import whose task died   ENABLE_JOB_WATCHDOG
    sync      periodic cover synchronisation            ENABLE_COVER_SYNC

All three sit behind the master switch `ENABLE_BACKGROUND_WORKERS`, which
defaults to **false**.

DUPLICATE PROTECTION
--------------------
A worker takes a lease row in Postgres (`worker_lease`) keyed by worker name
and heartbeats it. A second worker asking for the same name is refused. If the
holder dies, the lease goes stale and the next worker takes over.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import socket
import sys
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Optional



# ---------------------------------------------------------------------------
# Lease (duplicate-worker guard)
# ---------------------------------------------------------------------------
class LeaseUnavailable(RuntimeError):
    """Another process holds this worker name."""


class Lease:
    """A single-row claim in `worker_lease`, renewed with a heartbeat.

    Deliberately minimal: no queue, no scheduler, no distributed consensus.
    The API does not need any of that — it only needs "one worker per role".
    """

    def __init__(self, name: str, owner: str, ttl_seconds: float) -> None:
        self.name = name
        self.owner = owner
        self.ttl = max(30.0, float(ttl_seconds))
        self._heartbeat: asyncio.Task | None = None
        self._client: Any = None

    def _headers(self) -> dict[str, str]:
        key = settings.supabase_service_role_key
        return {"apikey": key, "Authorization": f"Bearer {key}"}

    def _url(self, table: str = "worker_lease") -> str:
        return f"{settings.supabase_url.rstrip('/')}/rest/v1/{table}"

    async def acquire(self) -> None:
        """Claim the lease, or raise LeaseUnavailable if someone else holds it."""
        import httpx

        self._client = httpx.AsyncClient(timeout=20.0)
        now = time.time()
        stale_before = now - self.ttl

        # Expire a stale claim first so a crashed holder cannot block forever.
        with contextlib.suppress(Exception):
            await self._client.delete(
                self._url(),
                params={"name": f"eq.{self.name}", "heartbeat_at": f"lt.{stale_before}"},
                headers=self._headers(),
            )

        row = {"name": self.name, "owner": self.owner,
               "acquired_at": now, "heartbeat_at": now}
        res = await self._client.post(
            self._url(),
            params={"on_conflict": "name"},
            headers={**self._headers(), "Content-Type": "application/json",
                     # A conflicting row leaves the existing owner untouched.
                     "Prefer": "resolution=ignore-duplicates,return=representation"},
            json=[row],
        )
        if res.status_code >= 400:
            raise LeaseUnavailable(
                f"could not take the '{self.name}' lease: {res.status_code} {res.text[:160]}"
            )
        if not res.json():
            raise LeaseUnavailable(
                f"another process already holds the '{self.name}' worker lease"
            )
        self._heartbeat = asyncio.create_task(self._renew(), name=f"lease-{self.name}")

    async def _renew(self) -> None:
        interval = max(5.0, self.ttl * LEASE_REFRESH_FRACTION)
        while True:
            try:
                await asyncio.sleep(interval)
                await self._client.patch(
                    self._url(),
                    params={"name": f"eq.{self.name}", "owner": f"eq.{self.owner}"},
                    headers={**self._headers(), "Content-Type": "application/json"},
                    json={"heartbeat_at": time.time()},
                )
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 — a missed beat must not kill the worker
                logger.warning("worker lease heartbeat failed for %s", self.name,
                               exc_info=True)

    async def release(self) -> None:
        if self._heartbeat:
            self._heartbeat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._heartbeat
            self._heartbeat = None
        if self._client:
            with contextlib.suppress(Exception):
                await self._client.delete(
                    self._url(),
                    params={"name": f"eq.{self.name}", "owner": f"eq.{self.owner}"},
                    headers=self._headers(),
                )
            await self._client.aclose()
            self._client = None

from app.core.config import settings

logger = logging.getLogger("app.worker")

# How often the lease is refreshed, as a fraction of its TTL.
LEASE_REFRESH_FRACTION = 1 / 3.0
# How often the watchdog checks whether a bulk import lost its task.


# ---------------------------------------------------------------------------
# Which workers are requested, and are they allowed?
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class WorkerPlan:
    """The resolved set of workers this process should run."""

    requested: dict[str, bool]          # role -> flag value from settings
    enabled: list[str]                  # roles that will actually run
    blocked: dict[str, str]             # role -> why it will NOT run

    @property
    def any_enabled(self) -> bool:
        return bool(self.enabled)


ROLE_SETTINGS: dict[str, str] = {
    "recovery": "enable_job_recovery",
    "watchdog": "enable_job_watchdog",
    "sync": "enable_cover_sync",
}


def resolve_plan(settings_obj: Any = None, *, force_recovery: bool = False) -> WorkerPlan:
    """Decide, purely from configuration, which workers may run.

    No I/O. The master switch wins: if `ENABLE_BACKGROUND_WORKERS` is not on,
    every role is blocked no matter what the individual flags say — a stray
    `ENABLE_JOB_RECOVERY=true` on a developer machine still does nothing.
    """
    s = settings_obj or settings
    requested = {
        role: bool(getattr(s, attr, False)) for role, attr in ROLE_SETTINGS.items()
    }
    if force_recovery:
        requested["recovery"] = True

    enabled: list[str] = []
    blocked: dict[str, str] = {}

    master = bool(getattr(s, "enable_background_workers", False))
    has_credentials = bool(getattr(s, "supabase_url", "")) and bool(
        getattr(s, "supabase_service_role_key", "")
    )

    for role in requested:
        if not requested[role]:
            blocked[role] = "disabled by configuration"
            continue
        if not master:
            blocked[role] = "ENABLE_BACKGROUND_WORKERS is off (master switch)"
            continue
        if not has_credentials:
            blocked[role] = "SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY missing"
            continue
        enabled.append(role)

    return WorkerPlan(requested=requested, enabled=enabled, blocked=blocked)


def default_owner_id() -> str:
    """`hostname:pid:uuid` — identifies this worker process in the lease row."""
    if settings.worker_id:
        return settings.worker_id
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"



# ---------------------------------------------------------------------------
# Running the workers
# ---------------------------------------------------------------------------
async def _recover_once(manager: Any) -> list[str]:
    """Resume interrupted jobs. Writes job rows — only ever called by the worker."""
    resumed = await manager.resume_interrupted()
    if resumed:
        logger.info("recovered %d interrupted job(s): %s", len(resumed), ", ".join(resumed))
    else:
        logger.info("recovery: no interrupted jobs to resume")
    return resumed


async def _watchdog_loop(manager: Any, stop: asyncio.Event) -> None:
    """Re-attach a bulk import whose task died. Same body as before, now opt-in."""
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=WATCHDOG_INTERVAL_SECONDS)
            return
        except asyncio.TimeoutError:
            pass
        try:
            await manager.watchdog_tick()
        except Exception:  # noqa: BLE001 — a tick must never kill the worker
            logger.warning("cover import watchdog tick failed", exc_info=True)


@dataclass
class RunningWorker:
    """Handles for the tasks a run started, so shutdown can be orderly."""

    stop: asyncio.Event
    tasks: list[asyncio.Task]
    leases: list[Lease]
    manager: Any = None

    async def stop_all(self) -> None:
        self.stop.set()
        for task in self.tasks:
            task.cancel()
        for task in self.tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        if self.manager is not None:
            with contextlib.suppress(Exception):
                await self.manager.shutdown()
        for lease in self.leases:
            with contextlib.suppress(Exception):
                await lease.release()

    def describe(self) -> str:
        return f"{len(self.leases)} lease(s), {len(self.tasks)} task(s)"


async def run_plan(
    plan: WorkerPlan,
    *,
    owner: str | None = None,
    lease_factory: Callable[[str, str, float], Lease] = Lease,
    stop_event: asyncio.Event | None = None,
    once: bool = False,
) -> RunningWorker:
    """Start exactly the workers in `plan`. Nothing else runs.

    `lease_factory` and `stop_event` are injectable so tests can drive this
    without a database or a real clock.
    """
    owner = owner or default_owner_id()
    stop = stop_event or asyncio.Event()
    running = RunningWorker(stop=stop, tasks=[], leases=[])

    if not plan.any_enabled:
        logger.info("worker: nothing enabled (%s)", _describe_blocks(plan))
        return running

    logger.info("worker %s starting: %s", owner, ", ".join(plan.enabled))

    # One lease for the whole worker process: two worker processes can never
    # run the same role at once. If the lease cannot be taken we start nothing.
    if settings.worker_lease_enabled:
        lease = lease_factory("background-worker", owner, settings.worker_lease_ttl_seconds)
        try:
            await lease.acquire()
            running.leases.append(lease)
            logger.info("worker lease acquired by %s", owner)
        except LeaseUnavailable as exc:
            logger.error("worker not started: %s", exc)
            return running
    else:
        logger.warning("worker lease disabled — ensure only one worker process runs")

    manager = None
    if any(role in plan.enabled for role in ("recovery", "watchdog")):
        from app.routers import cover_import

        manager = cover_import.init_manager()
        running.manager = manager

    if "recovery" in plan.enabled and manager is not None:
        await _recover_once(manager)

    if "watchdog" in plan.enabled and manager is not None:
        running.tasks.append(
            asyncio.create_task(_watchdog_loop(manager, stop), name="cover-import-watchdog")
        )

    if "sync" in plan.enabled:
        from app.services.cover_pipeline import run_sync_forever

        running.tasks.append(
            asyncio.create_task(run_sync_forever(stop), name="cover-sync")
        )

    if once:
        # A single pass (used by tests / one-shot runs): let sync finish once.
        logger.info("worker: --once, returning without waiting")

    return running


def _describe_blocks(plan: WorkerPlan) -> str:
    return "; ".join(f"{role}: {why}" for role, why in plan.blocked.items()) or "none"



# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def describe(plan: WorkerPlan) -> str:
    """Human-readable summary of the plan. Never prints secrets."""
    lines = ["background worker plan:"]
    for role in ("recovery", "watchdog", "sync"):
        state = "ENABLED " if role in plan.enabled else "disabled"
        why = "" if role in plan.enabled else f"  ({plan.blocked.get(role, 'off')})"
        lines.append(f"  {role:<9} {state}{why}")
    lines.append(f"  master switch ENABLE_BACKGROUND_WORKERS = "
                 f"{'on' if settings.enable_background_workers else 'off'}")
    lines.append(f"  lease enabled = {settings.worker_lease_enabled}")
    return "\n".join(lines)


async def _main(args: argparse.Namespace) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )

    plan = resolve_plan(
        force_recovery=args.recover_only,
    )
    print(describe(plan))

    if args.check:
        return 0

    if not plan.any_enabled:
        print("\nNothing to run. Enable workers deliberately:")
        print("  ENABLE_BACKGROUND_WORKERS=true  (master switch, required)")
        print("  ENABLE_JOB_RECOVERY=true        resume interrupted jobs")
        print("  ENABLE_JOB_WATCHDOG=true        re-attach a lost bulk import")
        print("  ENABLE_COVER_SYNC=true          periodic cover synchronisation")
        return 0

    if args.recover_only:
        # Explicit one-shot recovery: no watchdog, no sync, exits when done.
        running = await run_plan(plan, once=True)
        await running.stop_all()
        return 0

    running = await run_plan(plan)
    if not running.tasks and not running.leases:
        print("\nWorker did not start (see log above).")
        return 1

    print(f"\nworker running: {running.describe()} — Ctrl+C to stop")
    try:
        await asyncio.Event().wait()          # run until interrupted
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        print("\nshutting down worker...")
        await running.stop_all()
        print("worker stopped cleanly")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.worker",
        description="Run the explicitly enabled background workers.",
    )
    parser.add_argument("--check", action="store_true",
                        help="print the resolved worker plan and exit")
    parser.add_argument("--recover-only", action="store_true",
                        help="resume interrupted jobs once, then exit")
    return asyncio.run(_main(parser.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())

WATCHDOG_INTERVAL_SECONDS = 180.0
