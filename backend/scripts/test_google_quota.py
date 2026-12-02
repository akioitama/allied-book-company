"""Regression tests for the Google Books quota/cooldown/retry work (D1-D4).

Offline: no network, no database. Run:

    python -m scripts.test_google_quota
"""

from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from app.services.cover_import import google_books as gb  # noqa: E402
from app.services.cover_import import quota_state as qs  # noqa: E402
from app.services.cover_import import statuses  # noqa: E402

results: list[tuple[str, bool, str]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    results.append((label, bool(ok), detail))
    print(("  ok   " if ok else "  FAIL ") + label + (f"   [{detail}]" if detail and not ok else ""))


class Resp:
    def __init__(self, status: int, items=None) -> None:
        self.status_code = status
        self.text = "{}"
        self._items = items or []

    def json(self):
        return {"items": self._items}


class FakeHttp:
    """Returns a scripted sequence of responses / exceptions."""

    def __init__(self, script) -> None:
        self.script = list(script)
        self.calls = 0

    async def get(self, *a, **k):
        self.calls += 1
        step = self.script[min(self.calls - 1, len(self.script) - 1)]
        if isinstance(step, Exception):
            raise step          # httpx raises on transport errors, so the fake must too
        return step


def make_client(script):
    http = FakeHttp(script)
    client = gb.GoogleBooksClient(http)  # type: ignore[arg-type]
    client._last_call = 0.0
    settings.google_books_api_key = "test-key"
    settings.google_books_max_attempts = 3
    settings.google_books_backoff_base = 1.0001
    settings.google_books_backoff_max = 1.0002
    return client, http


VOLUME = {
    "id": "V1",
    "volumeInfo": {
        "title": "T",
        "authors": ["A"],
        "publisher": "P",
        "publishedDate": "2010",
        "industryIdentifiers": [{"type": "ISBN_13", "identifier": "9780306406157"}],
        "imageLinks": {"thumbnail": "https://books.google.com/x"},
    },
}


def run(coro):
    return asyncio.run(coro)


# 1 -------------------------------------------------------------------------
def test_429_then_recovery() -> None:
    print("\n1. 429 then recovery")
    client, http = make_client([Resp(429), Resp(200, [VOLUME])])
    cooldowns: list[float] = []

    async def on_cooldown(seconds):
        cooldowns.append(seconds)

    try:
        run(client.by_isbn("9780306406157", on_cooldown=on_cooldown))
        first = "unexpected success"
    except gb.GoogleBooksUnavailable as exc:
        first = str(exc)
    check("429 raises unavailable", "quota exceeded" in first, first)
    check("429 is NOT retried (one call)", http.calls == 1, str(http.calls))
    check("429 persists a cooldown", cooldowns == [gb._COOLDOWN_SECONDS], str(cooldowns))
    check("cooldown is active", client.cool_down_remaining() > 0)

    try:
        run(client.by_isbn("9780306406157"))
        blocked = "not blocked"
    except gb.GoogleBooksUnavailable as exc:
        blocked = str(exc)
    check("an active cooldown blocks further calls", "cool-down" in blocked, blocked)
    check("blocked call sent no request", http.calls == 1, str(http.calls))

    client._cooldown_until = 0.0
    volumes = run(client.by_isbn("9780306406157"))
    check("after the cooldown the lookup succeeds", len(volumes) == 1, str(volumes))


# 2 -------------------------------------------------------------------------
def test_500_then_success() -> None:
    print("\n2. 500 then success")
    client, http = make_client([Resp(500), Resp(200, [VOLUME])])
    volumes = run(client.by_isbn("9780306406157"))
    check("500 is retried", http.calls == 2, str(http.calls))
    check("retry returns the volume", len(volumes) == 1)


# 3 -------------------------------------------------------------------------
def test_503_exhausts_retries() -> None:
    print("\n3. repeated 503 exhausts retries")
    client, http = make_client([Resp(503)])
    try:
        run(client.by_isbn("9780306406157"))
        outcome = "unexpected success"
    except gb.GoogleBooksUnavailable as exc:
        outcome = str(exc)
    check("attempts capped at max_attempts", http.calls == settings.google_books_max_attempts, str(http.calls))
    check("exhaustion raises unavailable", "503" in outcome, outcome)


# 4 -------------------------------------------------------------------------
def test_timeout_then_success() -> None:
    print("\n4. network timeout then success")
    client, http = make_client([httpx.ReadTimeout("boom"), Resp(200, [VOLUME])])
    volumes = run(client.by_isbn("9780306406157"))
    check("timeout is retried", http.calls == 2, str(http.calls))
    check("recovered with the volume", len(volumes) == 1)


# 5 -------------------------------------------------------------------------
def test_permanent_4xx_not_retried() -> None:
    print("\n5. permanent 4xx is not retried")
    client, http = make_client([Resp(400)])
    try:
        run(client.by_isbn("9780306406157"))
        outcome = "unexpected success"
    except gb.GoogleBooksUnavailable as exc:
        outcome = str(exc)
    check("400 fails immediately", http.calls == 1, str(http.calls))
    check("400 reports unavailable", "400" in outcome, outcome)


# 6 -------------------------------------------------------------------------
class FakeStore:
    """Minimal store holding the SHARED daily Google counter (migration 010).

    Mirrors `reserve_google_quota`: the day's row is the single budget, and
    `granted` is 0 once the limit is reached. `jobs` records which job spent
    what, so tests can prove the counter is shared across jobs.
    """

    def __init__(self, day: str | None = None) -> None:
        self.day = day
        self.requests = 0
        self.limit = 900
        self.cooldown_until = None
        self.exhausted_at = None
        self.jobs: list[str] = []          # job ids that spent quota
        self.grants: list[tuple[str | None, int]] = []
        self.lock = asyncio.Lock()         # the DB row lock, for concurrency tests

    async def get_quota_daily(self, *, day):
        if day != self.day:
            return None
        return {
            "quota_day": self.day,
            "requests": self.requests,
            "limit_requests": self.limit,
            "cooldown_until": self.cooldown_until,
            "exhausted_at": self.exhausted_at,
        }

    async def reserve_google_quota(self, *, day, amount, limit, job_id=None):
        from app.services.cover_import import quota_state as _qs

        if self.day is None:
            self.day = day
        if day != self.day:               # a new quota day starts fresh
            self.day, self.requests = day, 0
            self.cooldown_until = None
            self.exhausted_at = None
        self.limit = int(limit)
        async with self.lock:             # SELECT ... FOR UPDATE in Postgres
            await asyncio.sleep(0)        # yield so racers actually interleave
            left = max(0, self.limit - self.requests)
            granted = min(max(1, int(amount)), left)
            if granted > 0:
                self.requests += granted
                self.jobs.append(job_id)
                self.grants.append((job_id, granted))
            else:
                self.exhausted_at = self.exhausted_at or _qs.datetime.now(
                    _qs.timezone.utc
                ).isoformat(timespec="seconds")
            return {
                "granted": granted,
                "requests": self.requests,
                "limit_requests": self.limit,
                "cooldown_until": self.cooldown_until,
                "exhausted_at": self.exhausted_at,
            }

    async def set_google_quota_cooldown(self, *, day, until):
        self.cooldown_until = until


def bound_runner(store, script, job_id="job-1"):
    """A real CoverImportRunner with the Google client faked and quota bound."""
    from app.services.cover_import.runner import CoverImportRunner

    runner = CoverImportRunner.__new__(CoverImportRunner)
    runner.store = store  # type: ignore[assignment]
    runner.limiter = None  # type: ignore[assignment]
    runner._multi_source = True
    runner._quota = {}
    runner._quota_job_id = None
    from app.services.cover_import.sources import FallbackResolver

    resolver = FallbackResolver.__new__(FallbackResolver)
    http = FakeHttp(script)
    resolver._google = gb.GoogleBooksClient(http)  # type: ignore[assignment]
    resolver._google._last_call = 0.0
    resolver._openlibrary = None  # type: ignore[assignment]
    resolver._lookups = {}
    resolver.lookup_hits = resolver.lookup_misses = 0
    runner._resolver = resolver
    runner.bind_google_quota(job_id)
    return runner, resolver, http


def test_daily_counter_and_retries() -> None:
    print("\n6/8. daily counter persistence, retries counted, reset")
    settings.google_books_daily_limit = 3
    store = FakeStore()
    runner, resolver, http = bound_runner(store, [Resp(500), Resp(200, [VOLUME])])
    books = SimpleNamespace(title="T", author="A", publishers="P", year="2010", binding="", isbn="9780306406157")
    resolver.resolve  # noqa: B018 - verify attribute exists

    run(resolver._google_outcome(books, "9780306406157"))
    check("retry counted toward the daily quota (2 requests)",
          store.requests == 2, str(store.requests))

    # Exhaust the budget, then confirm no further request leaves.
    run(resolver._google_outcome(books, "9780306406158"))
    before = http.calls
    outcome = run(resolver._google_outcome(books, "9780306406159"))
    check("budget exhausted -> unavailable", outcome.state == "unavailable", outcome.state)
    check("no request sent for an unprocessed book when the limit is reached",
          http.calls == before, f"{before}->{http.calls}")
    check("limit reached is not reported as not_found", outcome.state != "not_found")
    check("shared counter never exceeds the limit", store.requests <= store.limit,
          f"{store.requests}/{store.limit}")

    # Date rollover resets the counter.
    stale = {"requests": 3, "counted_on": "2000-01-01", "limit": 900}
    rolled = qs.normalise(stale)
    check("counter resets on a new day", rolled["requests"] == 0, str(rolled))
    check("current quota day is today", rolled["counted_on"] == qs.quota_date())


# 7 -------------------------------------------------------------------------
def test_restart_during_cooldown() -> None:
    print("\n7. worker restart while cooldown is active")
    settings.google_books_daily_limit = 900
    store = FakeStore()
    runner, resolver, http = bound_runner(store, [Resp(429)])
    books = SimpleNamespace(title="T", author="A", publishers="P", year="2010", binding="", isbn="9780306406157")
    run(resolver._google_outcome(books, "9780306406157"))
    check("429 persisted a cooldown on the shared counter",
          bool(store.cooldown_until), str(store.cooldown_until))

    # Simulate a restart: a brand-new runner reading the same shared counter.
    runner2, resolver2, http2 = bound_runner(store, [Resp(200, [VOLUME])])
    outcome = run(resolver2._google_outcome(books, "9780306406157"))
    check("restarted worker still sees the cooldown", outcome.state == "unavailable", outcome.state)
    check("restarted worker sends no request", http2.calls == 0, str(http2.calls))

    # An expired cooldown is ignored safely.
    store.cooldown_until = "2000-01-01T00:00:00+00:00"
    runner3, resolver3, http3 = bound_runner(store, [Resp(200, [VOLUME])])
    outcome3 = run(resolver3._google_outcome(books, "9780306406157"))
    check("expired cooldown does not block", outcome3.state != "unavailable", outcome3.state)
    check("expired cooldown issues the request", http3.calls == 1, str(http3.calls))


# 9 -------------------------------------------------------------------------
def test_quota_exhaustion_is_resumable() -> None:
    print("\n9. quota exhaustion -> resumable, then resume after reset")
    from app.services.cover_import.runner import CoverImportRunner
    from app.services.cover_import.sources import LookupResult, SourceOutcome

    runner = CoverImportRunner.__new__(CoverImportRunner)
    runner._multi_source = True
    seen: list[tuple[str, str]] = []

    async def fake_defer(item, message):
        seen.append(("defer", message))
        item["status"] = statuses.PENDING
        return SimpleNamespace(status=statuses.PENDING, detail=message)

    async def fake_not_found(item, message):
        seen.append(("not_found", message))
        item["status"] = statuses.NOT_FOUND
        return SimpleNamespace(status=statuses.NOT_FOUND, detail=message)

    async def fake_update(item_id, **patch):
        return None

    runner._defer = fake_defer  # type: ignore[assignment]
    runner._not_found = fake_not_found  # type: ignore[assignment]
    runner._update_item = fake_update  # type: ignore[assignment]

    async def exhausted(book, isbn, exclude_amazon_cover=False):
        return LookupResult(outcomes=[SourceOutcome(
            "google-books", "unavailable",
            detail="Google Books daily limit reached (900/900 for 2026-11-29)",
        )])

    runner._resolver = SimpleNamespace(resolve=exhausted, status=lambda: {})
    # Phase 6: a row with no WEB LINK is now searched on Amazon by ISBN, so the
    # runner needs its store/limiter. Stub them as "marketplace unavailable" so
    # the Google quota-exhaustion behaviour under test is what gets exercised.
    import asyncio as _asyncio
    from types import SimpleNamespace as _NS

    async def _no_cached(*a, **k):
        return None

    class _Limiter:
        def is_blocked(self, host):
            return True

        def blocked_reason(self, host):
            return f"{host}: held for this test"

    runner.store = _NS()  # type: ignore[assignment]
    runner.limiter = _Limiter()  # type: ignore[assignment]
    runner._defer = fake_defer  # type: ignore[assignment]
    runner._not_found = fake_not_found  # type: ignore[assignment]
    runner._update_item = fake_update  # type: ignore[assignment]
    item = {"id": "i1", "code": "C1", "isbn": "9780306406157", "web_link": "",
            "book_row": {}, "status": "Pending", "history": []}
    outcome = run(runner.resolve_sources(item, SimpleNamespace(), "9780306406157"))

    check("daily limit -> deferred", seen and seen[0][0] == "defer", str(seen))
    check("daily limit -> Pending (resumable)", outcome.status == statuses.PENDING, outcome.status)
    check("daily limit is never Not Found", outcome.status != statuses.NOT_FOUND)
    check("Pending is not terminal", statuses.PENDING not in statuses.TERMINAL)

    # After the counter resets the same row is picked up and can succeed.
    fresh = qs.normalise({"requests": 900, "counted_on": "2000-01-01", "limit": 900})
    check("after reset the budget is available again", not qs.exhausted(fresh), str(fresh))

    async def found(book, isbn, exclude_amazon_cover=False):
        return LookupResult(outcomes=[SourceOutcome("google-books", "not_found", detail="no volume")])

    runner._resolver = SimpleNamespace(resolve=found, status=lambda: {})
    seen.clear()
    item2 = dict(item, status="Pending")
    outcome2 = run(runner.resolve_sources(item2, SimpleNamespace(), "9780306406157"))
    check("resumed row is processed again", bool(seen), str(seen))
    check("a genuine no-result afterwards is Not Found",
          outcome2.status == statuses.NOT_FOUND, outcome2.status)


# 8 -------------------------------------------------------------------------
def test_shared_quota_across_jobs() -> None:
    """Two different jobs must spend from ONE daily budget."""
    print("\n8. shared quota across different jobs")
    settings.google_books_daily_limit = 4
    store = FakeStore()
    books = SimpleNamespace(title="T", author="A", publishers="P", year="2010",
                            binding="", isbn="9780306406157")

    # Job A spends 3 requests (500 then 200 = 2, then one more).
    a, ra, ha = bound_runner(store, [Resp(500), Resp(200, [VOLUME])], job_id="job-A")
    run(ra._google_outcome(books, "9780306406157"))
    run(ra._google_outcome(books, "9780306406158"))
    check("job A spent from the shared counter", store.requests == 3, str(store.requests))

    # Job B starts with only 1 request left — NOT its own fresh 4.
    b, rb, hb = bound_runner(store, [Resp(200, [VOLUME])], job_id="job-B")
    outcome = run(rb._google_outcome(books, "9780306406159"))
    check("job B sees the shared remaining budget", store.requests == 4, str(store.requests))
    check("job B's last allowed request succeeds", outcome.state != "unavailable", outcome.state)

    # Now the budget is spent: job B cannot send another.
    before = hb.calls
    outcome2 = run(rb._google_outcome(books, "9780306406160"))
    check("second job gets no private allowance", outcome2.state == "unavailable", outcome2.state)
    check("no request sent once the shared budget is spent",
          hb.calls == before, f"{before}->{hb.calls}")
    check("both jobs are recorded against the shared counter",
          set(store.jobs) == {"job-A", "job-B"}, str(set(store.jobs)))
    check("shared usage never exceeds the limit", store.requests <= settings.google_books_daily_limit,
          f"{store.requests}/{settings.google_books_daily_limit}")


# 9 -------------------------------------------------------------------------
def test_concurrent_workers_cannot_overspend() -> None:
    """Many jobs racing for the final requests must not exceed the budget."""
    print("\n9. concurrent workers competing for the last allowance")
    settings.google_books_daily_limit = 5
    store = FakeStore()
    workers = 20
    granted_total = 0

    async def one(job_id):
        nonlocal granted_total
        row = await store.reserve_google_quota(
            day=qs.quota_date(), amount=1, limit=settings.google_books_daily_limit,
            job_id=job_id,
        )
        granted_total += int(row.get("granted") or 0)
        return row

    async def race():
        return await asyncio.gather(*(one(f"job-{i}") for i in range(workers)))

    rows = run(race())
    check(f"{workers} concurrent reservations granted exactly {settings.google_books_daily_limit}",
          granted_total == settings.google_books_daily_limit, str(granted_total))
    check("the shared counter equals the limit (never above)",
          store.requests == settings.google_books_daily_limit, str(store.requests))
    check("the rest were refused, not double-granted",
          sum(1 for r in rows if int(r.get("granted") or 0) == 0) == workers - settings.google_books_daily_limit,
          str([r.get("granted") for r in rows]))
    check("exhaustion is recorded", bool(store.exhausted_at), str(store.exhausted_at))


# 10 ------------------------------------------------------------------------
def test_restart_persistence() -> None:
    """A restarted worker reads the counter from storage, not from memory."""
    print("\n10. shared counter survives an API restart")
    settings.google_books_daily_limit = 10
    store = FakeStore()
    books = SimpleNamespace(title="T", author="A", publishers="P", year="2010",
                            binding="", isbn="9780306406157")
    a, ra, ha = bound_runner(store, [Resp(200, [VOLUME])], job_id="job-A")
    run(ra._google_outcome(books, "9780306406157"))
    used = store.requests
    check("before restart the counter is stored", used == 1, str(used))

    # A brand-new manager/runner (fresh process) — no in-memory state carried.
    b, rb, hb = bound_runner(store, [Resp(200, [VOLUME])], job_id="job-B")
    check("restarted worker starts from an empty in-memory mirror", rb.lookup_misses == 0 and hb.calls == 0)
    run(rb._google_outcome(books, "9780306406158"))
    check("restart continued the SAME counter (2, not 1)",
          store.requests == 2, str(store.requests))


# 11 ------------------------------------------------------------------------
def test_utc_daily_rollover() -> None:
    """A new quota day gives a fresh budget; the old day is not reused."""
    print("\n11. UTC daily rollover")
    before_limit = settings.google_books_daily_limit
    settings.google_books_daily_limit = 2
    store = FakeStore()
    today = qs.quota_date()

    async def spend(day, job):
        return await store.reserve_google_quota(day=day, amount=1, limit=2, job_id=job)

    run(spend(today, "job-A"))
    run(spend(today, "job-A"))
    r = run(spend(today, "job-A"))
    check("today's budget is spent", int(r.get("granted") or 0) == 0, str(r))

    tomorrow = qs.quota_date(datetime.now(timezone.utc) + timedelta(days=1))
    check("tomorrow is a different quota day", tomorrow != today, f"{today} vs {tomorrow}")
    r2 = run(spend(tomorrow, "job-B"))
    check("a new day grants a fresh budget", int(r2.get("granted") or 0) == 1, str(r2))
    check("the new day's counter restarts at 1", int(r2.get("requests") or 0) == 1, str(r2))

    settings.google_books_daily_limit = before_limit


# 12 ------------------------------------------------------------------------
def test_per_job_batch_cap() -> None:
    """A per-job cap must stop Google work without spending the shared budget."""
    print("\n12. per-job batch cap (today's 500-request ceiling)")
    settings.google_books_daily_limit = 900
    store = FakeStore()
    books = SimpleNamespace(title="T", author="A", publishers="P", year="2010",
                            binding="", isbn="9780306406157")

    # Job capped at 2 requests, shared budget 900.
    a, ra, ha = bound_runner(store, [Resp(200, [VOLUME])], job_id="job-cap")
    ra.on_request  # exists
    # re-bind with a cap
    a.bind_google_quota("job-cap", job_limit=2)

    run(ra._google_outcome(books, "9780306406157"))
    run(ra._google_outcome(books, "9780306406158"))
    check("job spent its cap", store.requests == 2, str(store.requests))

    before = ha.calls
    outcome = run(ra._google_outcome(books, "9780306406159"))
    check("cap reached -> unavailable", outcome.state == "unavailable", outcome.state)
    check("cap reached sends no request", ha.calls == before, f"{before}->{ha.calls}")
    check("cap is NOT Not Found", outcome.state != "not_found", outcome.state)
    check("shared daily budget not exhausted by the cap",
          store.requests < settings.google_books_daily_limit,
          f"{store.requests}/{settings.google_books_daily_limit}")

    # A different job is unaffected by another job's cap.
    b, rb, hb = bound_runner(store, [Resp(200, [VOLUME])], job_id="job-other")
    out2 = run(rb._google_outcome(books, "9780306406160"))
    check("another job can still use the shared budget", out2.state != "unavailable",
          out2.state)
    check("shared counter grew past job-cap", store.requests == 3, str(store.requests))


def main() -> int:
    test_429_then_recovery()
    test_500_then_success()
    test_503_exhausts_retries()
    test_timeout_then_success()
    test_permanent_4xx_not_retried()
    test_daily_counter_and_retries()
    test_restart_during_cooldown()
    test_quota_exhaustion_is_resumable()
    test_shared_quota_across_jobs()
    test_concurrent_workers_cannot_overspend()
    test_restart_persistence()
    test_utc_daily_rollover()
    test_per_job_batch_cap()

    failed = [(l, d) for l, ok, d in results if not ok]
    print("\n" + "=" * 70)
    print(f"{len(results) - len(failed)} passed · {len(failed)} failed · {len(results)} checks")
    for label, detail in failed:
        print(f"  FAIL  {label}   [{detail}]")
    print("=" * 70)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
