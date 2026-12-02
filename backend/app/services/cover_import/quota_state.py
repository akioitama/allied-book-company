"""Durable Google Books quota state: daily request counter + cooldown.

Two scopes exist and they are deliberately different:

* **Shared (current)** — one counter per quota day for the whole application,
  in `public.cover_import_quota_daily` (migration 010). Every Google request
  from every job spends from the same daily budget, and the increment is a
  single atomic Postgres call (`reserve_google_quota`), so concurrent workers
  cannot both take the last request. See `Store.reserve_google_quota`.

* **Per-job (legacy)** — `amazon_isbn_jobs.params['google_quota']`. Historical
  jobs still carry this blob; it is never rewritten or reinterpreted.

State shape (unchanged, so both scopes serialise identically):

    {
      "requests": 412,          # requests actually sent today (retries included)
      "counted_on": "2026-11-29",   # date (in the configured timezone) of that count
      "limit": 900,
      "cooldown_until": 1764451200, # unix seconds; 0 when none
      "exhausted_at": "2026-11-29T23:10:00+00:00"  # informational
    }

Date boundary: midnight in `GOOGLE_BOOKS_QUOTA_TIMEZONE` (default **UTC**).
When the stored `counted_on` is not today, the counter is treated as 0 — the
reset is implicit, so no scheduled job is needed and an expired cooldown is
simply ignored.

Scope limit: this counter only sees requests *this application* sends. It
cannot account for other clients of the same Google Cloud project, so 900
application requests does not by itself guarantee staying under a 1,000
project-wide quota.

Time zones are handled with `datetime.timezone` only: Windows ships no tz
database and `tzdata` is an optional wheel, so relying on `zoneinfo` would make
even "UTC" raise `ZoneInfoNotFoundError`. Fixed offsets (`+05:00`) and
`UTC`/`GMT` are therefore the supported forms.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

STATE_KEY = "google_quota"

_OFFSET = re.compile(r"^(?:UTC|GMT)?([+-])(\d{1,2})(?::?(\d{2}))?$", re.IGNORECASE)


def _tz() -> tzinfo:
    """Parse the configured zone without any external tz database."""
    name = (settings.google_books_quota_timezone or "UTC").strip()
    if name.upper() in {"UTC", "GMT", "Z"}:
        return timezone.utc
    match = _OFFSET.match(name)
    if match:
        sign = -1 if match.group(1) == "-" else 1
        hours = int(match.group(2))
        minutes = int(match.group(3) or 0)
        return timezone(sign * timedelta(hours=hours, minutes=minutes))
    logger.warning("GOOGLE_BOOKS_QUOTA_TIMEZONE %r is not a fixed offset — using UTC", name)
    return timezone.utc


def quota_date(now: Optional[datetime] = None) -> str:
    """The current quota day (`YYYY-MM-DD`) in the configured timezone."""
    moment = now or datetime.now(timezone.utc)
    return moment.astimezone(_tz()).date().isoformat()


def blank_state(now: Optional[datetime] = None) -> dict[str, Any]:
    return {
        "requests": 0,
        "counted_on": quota_date(now),
        "limit": int(settings.google_books_daily_limit),
        "cooldown_until": 0,
        "exhausted_at": None,
    }


def state_from_day_row(row: Optional[dict], now: Optional[datetime] = None) -> dict[str, Any]:
    """Build the shared state from a `cover_import_quota_daily` row.

    `cooldown_until`/`exhausted_at` arrive as ISO strings from PostgREST; an
    unparseable value is treated as "no cooldown" rather than blocking Google
    forever.
    """
    moment = now or datetime.now(timezone.utc)
    out = blank_state(moment)
    if not row:
        return out
    if row.get("quota_day"):
        out["counted_on"] = str(row["quota_day"])
    if row.get("requests") is not None:
        out["requests"] = int(row["requests"])
    if row.get("limit_requests"):
        out["limit"] = int(row["limit_requests"])
    until = row.get("cooldown_until")
    if until:
        if isinstance(until, (int, float)):
            out["cooldown_until"] = int(until)
        else:
            try:
                parsed = datetime.fromisoformat(str(until).replace("Z", "+00:00"))
                out["cooldown_until"] = int(parsed.timestamp())
            except ValueError:
                out["cooldown_until"] = 0
    out["exhausted_at"] = row.get("exhausted_at")
    out["limit"] = int(out.get("limit") or settings.google_books_daily_limit)
    return normalise(out, moment)


def normalise(state: Optional[dict], now: Optional[datetime] = None) -> dict[str, Any]:
    """Load a stored state, rolling the counter over at the date boundary."""
    moment = now or datetime.now(timezone.utc)
    out = {**blank_state(moment), **(state or {})}
    today = quota_date(moment)
    if out.get("counted_on") != today:
        # A new quota day: the counter restarts. An expired cooldown is dropped.
        out["requests"] = 0
        out["counted_on"] = today
    if int(out.get("cooldown_until") or 0) <= int(moment.timestamp()):
        out["cooldown_until"] = 0
    out["limit"] = int(out.get("limit") or settings.google_books_daily_limit)
    return out


def remaining(state: Optional[dict], now: Optional[datetime] = None) -> int:
    current = normalise(state, now)
    return max(0, int(current["limit"]) - int(current["requests"]))


def exhausted(state: Optional[dict], now: Optional[datetime] = None) -> bool:
    return remaining(state, now) <= 0


def cooled_down(state: Optional[dict], now: Optional[datetime] = None) -> int:
    """Seconds left on an active cooldown (0 when none)."""
    current = normalise(state, now)
    left = int(current.get("cooldown_until") or 0) - int((now or datetime.now(timezone.utc)).timestamp())
    return max(0, left)


def with_request(state: Optional[dict], now: Optional[datetime] = None) -> dict[str, Any]:
    """Return the state after one outgoing request (retries count too)."""
    current = normalise(state, now)
    current["requests"] = int(current["requests"]) + 1
    return current


def with_cooldown(state: Optional[dict], seconds: float, now: Optional[datetime] = None) -> dict[str, Any]:
    moment = now or datetime.now(timezone.utc)
    current = normalise(state, moment)
    current["cooldown_until"] = int(moment.timestamp() + max(0.0, seconds))
    current["exhausted_at"] = moment.isoformat(timespec="seconds")
    return current
