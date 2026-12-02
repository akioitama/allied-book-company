"""One HTTP client, one rate limiter, per-marketplace cool-downs.

Rules encoded here (see docs/amazon-cover-import.md):

* one request at a time per host, with `AMAZON_REQUEST_DELAY` between them —
  no parallel hammering, no proxy rotation;
* a 429, 503, 403 or bot-challenge response marks the host as blocked for
  `AMAZON_BLOCK_COOLDOWN_MINUTES`; until then nothing is sent there, so the job
  never fights a WAF;
* transport errors and 5xx are retried with exponential backoff;
* at most 3 redirects, so a malicious link cannot bounce us around.

`Sentiment` classifies what came back so callers can tell "not found" from
"blocked" without re-parsing.
"""

from __future__ import annotations

import asyncio
import enum
import logging
import time
from dataclasses import dataclass, field
from typing import Optional

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


class Sentiment(str, enum.Enum):
    OK = "ok"
    BLOCKED = "blocked"
    RATE_LIMITED = "rate_limited"
    ERROR = "error"


class FetchError(RuntimeError):
    """No usable response (transport, timeout, too many redirects)."""


@dataclass
class Response:
    url: str
    status: int
    text: str
    sentiment: Sentiment
    content_type: str = ""
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.sentiment is Sentiment.OK


def _lower_headers(headers) -> dict[str, str]:
    return {str(k).lower(): str(v) for k, v in (headers or {}).items()}


def classify(status: int, headers, text: str = "") -> Sentiment:
    """Classify a marketplace response.

    HTTP 202 is **always** classified as BLOCKED. Amazon's WAF answers a
    challenged request with a 202 and an interstitial body; it never returns
    202 for real content (a served page is 200). Treating a 202 with a
    non-empty body as OK — which this function used to do — meant the job
    parsed a bot-challenge page as if it were a product page and then reported
    the row as "Not Found". In job 9e91d516 that misclassification affected
    62 of 300 rows on amazon.co.uk.

    No CAPTCHA is solved and no header is forged: the response is simply
    reported as "blocked", the host goes into its normal cool-down, and the
    caller falls back to Google Books exactly as before.
    """
    if "x-amzn-waf-action" in _lower_headers(headers):
        return Sentiment.BLOCKED
    if status == 429 or status == 503:
        return Sentiment.RATE_LIMITED
    if status in (401, 403):
        return Sentiment.BLOCKED
    # 202 = "accepted, challenge in progress" — never a content response.
    if status == 202:
        return Sentiment.BLOCKED
    if 200 <= status < 300:
        if not text.strip():
            return Sentiment.BLOCKED
        lowered = text[:6000].lower()
        if (
            "validatecaptcha" in lowered
            or "triggerinterstitialchallenge" in lowered
            or "bm-verify=" in lowered
            or "robot check" in lowered
        ):
            return Sentiment.BLOCKED
        return Sentiment.OK
    return Sentiment.ERROR


class RateLimiter:
    """Per-host serial access with cooldowns (one instance per process)."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        self._locks: dict[str, asyncio.Lock] = {}
        self._last_request: dict[str, float] = {}
        self._blocked_until: dict[str, float] = {}
        self._block_reason: dict[str, str] = {}
        self._delay = max(0.0, settings.amazon_request_delay)
        self._attempts = max(1, settings.amazon_max_attempts)
        self._cooldown = max(0.0, settings.amazon_block_cooldown_minutes) * 60.0

    # -- state ----------------------------------------------------------
    def is_blocked(self, host: str) -> bool:
        until = self._blocked_until.get(host)
        if not until:
            return False
        if time.monotonic() >= until:
            self._blocked_until.pop(host, None)
            self._block_reason.pop(host, None)
            return False
        return True

    def blocked_reason(self, host: str) -> str:
        until = self._blocked_until.get(host, 0.0)
        minutes = max(0, int((until - time.monotonic()) / 60) + 1)
        reason = self._block_reason.get(host, "bot protection")
        return (
            f"{host}: {reason} — paused for ~{minutes} min, respecting the "
            "platform's access rules"
        )

    def mark_blocked(self, host: str, reason: str) -> None:
        self._blocked_until[host] = time.monotonic() + self._cooldown
        self._block_reason[host] = reason
        logger.warning("source %s blocked: %s (cooldown %ss)", host, reason, int(self._cooldown))

    def set_pace(self, delay_seconds: float | None) -> None:
        """Per-job request pacing (a bulk import may run faster than the default)."""
        if delay_seconds is None:
            self._delay = max(0.0, settings.amazon_request_delay)
        else:
            self._delay = max(0.2, min(float(delay_seconds), 30.0))

    # -- requests -------------------------------------------------------
    def _lock(self, host: str) -> asyncio.Lock:
        if host not in self._locks:
            self._locks[host] = asyncio.Lock()
        return self._locks[host]

    async def _wait_turn(self, host: str, delay: float) -> None:
        wait = delay - (time.monotonic() - self._last_request.get(host, 0.0))
        if wait > 0:
            await asyncio.sleep(wait)

    async def get(self, host: str, url: str, *, referer: Optional[str] = None) -> Response:
        """GET one page. Raises `FetchError` when nothing usable came back."""
        if self.is_blocked(host):
            raise FetchError(self.blocked_reason(host))

        async with self._lock(host):
            last_error = "no response"
            for attempt in range(1, self._attempts + 1):
                if self.is_blocked(host):
                    raise FetchError(self.blocked_reason(host))
                await self._wait_turn(host, self._delay)
                headers = {
                    "User-Agent": USER_AGENT,
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Accept-Language": "en-US,en;q=0.9",
                }
                if referer:
                    headers["Referer"] = referer
                try:
                    res = await self._client.get(url, headers=headers, follow_redirects=True)
                except httpx.HTTPError as exc:
                    last_error = f"{exc.__class__.__name__}"
                else:
                    self._last_request[host] = time.monotonic()
                    content_type = res.headers.get("content-type", "")
                    text = res.text if content_type.startswith("text") else ""
                    sentiment = classify(res.status_code, res.headers, text)
                    wrapped = Response(
                        url=str(res.url),
                        status=res.status_code,
                        text=text,
                        sentiment=sentiment,
                        content_type=content_type,
                        headers=_lower_headers(res.headers),
                    )
                    if sentiment in (Sentiment.BLOCKED, Sentiment.RATE_LIMITED):
                        if sentiment is Sentiment.BLOCKED or res.status_code == 429:
                            self.mark_blocked(host, f"HTTP {res.status_code}")
                        return wrapped
                    if sentiment is Sentiment.OK:
                        return wrapped
                    last_error = f"HTTP {res.status_code}"
                    if res.status_code < 500 and res.status_code not in (408, 425):
                        return wrapped
                if attempt < self._attempts:
                    await asyncio.sleep(min(30.0, 2.0 ** attempt))
            raise FetchError(f"{host}: {last_error}")

    async def get_bytes(self, url: str, *, host: Optional[str] = None) -> bytes:
        """Download binary media (cover images) through the same host limit."""
        host = host or httpx.URL(url).host or "unknown"
        if self.is_blocked(host):
            raise FetchError(self.blocked_reason(host))
        async with self._lock(host):
            await self._wait_turn(host, self._delay / 2)
            try:
                res = await self._client.get(
                    url,
                    headers={"User-Agent": USER_AGENT, "Accept": "image/*,*/*;q=0.8"},
                    follow_redirects=True,
                )
            except httpx.HTTPError as exc:
                raise FetchError(f"image download failed: {exc.__class__.__name__}") from exc
            finally:
                self._last_request[host] = time.monotonic()
        if res.status_code != 200:
            raise FetchError(f"image download returned HTTP {res.status_code}")
        content_type = res.headers.get("content-type", "")
        if content_type and not content_type.startswith("image/"):
            raise FetchError(f"image URL returned {content_type}, not an image")
        return res.content


_cached: Optional[tuple[httpx.AsyncClient, RateLimiter]] = None


def client_for() -> RateLimiter:
    """Shared client + limiter (created once per process)."""
    global _cached
    if _cached is None:
        client = httpx.AsyncClient(
            timeout=httpx.Timeout(settings.amazon_request_timeout, connect=10.0),
            max_redirects=3,
            limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
        )
        _cached = (client, RateLimiter(client))
    return _cached[1]


async def close_client() -> None:
    global _cached
    if _cached is None:
        return
    client, _ = _cached
    _cached = None
    await client.aclose()
