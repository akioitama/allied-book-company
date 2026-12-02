from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    supabase_url: str = ""
    supabase_service_role_key: str = ""
    supabase_jwt_secret: str = ""

    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""

    cors_origins: str = "http://localhost:3000"
    demo_mode: bool = True

    # ------------------------------------------------------------------
    # Background workers — OFF unless explicitly enabled.
    #
    # Starting the API must never resume jobs, restart cover imports, or run
    # a cover sync by itself: those operations write to the database, and a
    # developer's laptop, a staging deploy, or a second API instance must not
    # trigger them. Every worker is opt-in and defaults to disabled, so a
    # missing environment variable is always the safe answer.
    #
    # Master switch: when false, NOTHING below runs, whatever the others say.
    # Workers normally run in a dedicated process (python -m app.worker);
    # see docs/background-workers.md.
    # ------------------------------------------------------------------
    enable_background_workers: bool = False

    # Resume jobs a previous process left running/interrupted. Writes job
    # rows and can restart an auto_start cover import — never implicit.
    enable_job_recovery: bool = False

    # Re-attach a long bulk import whose task died (every ~3 minutes).
    enable_job_watchdog: bool = False

    # Periodic cover synchronisation (retries, backfills, generated covers).
    enable_cover_sync: bool = False

    # A single lease row in Postgres stops two processes from running the
    # same worker. Disable only if running exactly one worker by design.
    worker_lease_enabled: bool = True
    # How long a lease stays valid without a heartbeat (seconds).
    worker_lease_ttl_seconds: float = 180.0
    # Identifies this worker process in the lease row / logs.
    worker_id: str = ""

    # Optional — unauthenticated Google Books works at low volume; key helps under load
    google_books_api_key: str = ""
    admin_api_key: str = ""
    redis_url: str = ""  # optional shared cover cache, e.g. redis://localhost:6379/0

    # Background cover synchronization (see app/services/cover_pipeline.py)
    # Kept for the sync interval/retry knobs; the on/off switch is
    # enable_cover_sync above.
    cover_sync_interval_hours: float = 6.0
    # Books that failed every provider are retried after this many days.
    cover_retry_days: int = 7
    # Branded JPEG when no free-source cover exists (eliminates placeholders).
    cover_generate_fallback: bool = True

    # Admin dashboard (/admin/cover-import) — password -> short-lived signed token
    admin_password: str = ""
    admin_email: str = ""
    admin_session_hours: float = 12.0

    # ------------------------------------------------------------------
    # Amazon ISBN cover import (app/services/cover_import, docs/amazon-cover-import.md)
    # ------------------------------------------------------------------
    # All of these have sane defaults; the Settings class reads the .env file,
    # so an AMAZON_* value in backend/.env overrides them without a code change.
    amazon_batch_size: int = 20
    # Marketplaces are searched one request at a time; this is the pause between
    # two directory/search requests. Raise it if Amazon starts throttling.
    amazon_request_delay: float = 2.5
    amazon_request_timeout: float = 35.0
    amazon_max_attempts: int = 3
    # After a WAF challenge / CAPTCHA / 429 a marketplace is skipped for this
    # long. The job keeps going: those rows are flagged for manual review.
    amazon_block_cooldown_minutes: float = 30.0
    # Google Shopping may only be used to LOCATE the Amazon product page for
    # the exact ISBN (the cover always comes from Amazon). On by default; each
    # row located this way still needs Amazon's own ISBN to match.
    amazon_google_assist: bool = True
    # When true, a Google-located row that Amazon's own page verifies is
    # auto-approved instead of queued for manual review.
    amazon_allow_google_assisted: bool = False
    # Reuse verified ISBN -> ASIN matches from earlier jobs instead of
    # re-searching the product page is still fetched, so the image is current).
    amazon_reuse_search_cache: bool = True
    # Amazon search by ISBN when the row has no WEB LINK. The marketplace named
    # in WEB LINK always wins; this default is used ONLY when the link is empty
    # and the ISBN is valid. A WEB LINK pointing at a non-marketplace host is an
    # error, never silently rewritten to Amazon.
    amazon_default_domain: str = "amazon.com"
    amazon_isbn_search_without_link: bool = True

    # ------------------------------------------------------------------
    # Multi-source cover retrieval (cover_import/sources.py)
    # Order: amazon (WEB LINK host) -> google-books -> open-library -> manual.
    # Every source must prove the ISBN; a different ISBN never auto-applies.
    # ------------------------------------------------------------------
    cover_fallback_enabled: bool = True
    cover_fallback_google_enabled: bool = True
    # Google Books request budget. The account's real quota is NOT assumed: set
    # GOOGLE_BOOKS_DAILY_LIMIT to whatever the Google Cloud project shows. The
    # counter resets at midnight in GOOGLE_BOOKS_QUOTA_TIMEZONE (default UTC).
    google_books_daily_limit: int = 900
    google_books_quota_timezone: str = "UTC"
    # Bounded retries for 5xx / transient network errors (429 is never retried).
    google_books_max_attempts: int = 3
    google_books_backoff_base: float = 1.5
    google_books_backoff_max: float = 20.0
    # Open Library may only run when the admin has confirmed its usage terms.
    cover_fallback_openlibrary_enabled: bool = False
    # Open Library asks bulk users to stay slow; one lookup every N seconds.
    cover_fallback_openlibrary_delay: float = 1.5

    # ------------------------------------------------------------------
    # Amazon Creators API (successor of the deprecated PA-API 5.0).
    # Requires an Amazon Associates account with >= 10 qualifying sales in the
    # last 30 days. BOTH flags must be set before the source is used; until
    # then it is reported as unavailable rather than silently substituted.
    # ------------------------------------------------------------------
    amazon_creators_enabled: bool = False
    amazon_creators_eligibility_confirmed: bool = False
    amazon_creators_access_key: str = ""
    amazon_creators_secret_key: str = ""
    amazon_creators_partner_tag: str = ""
    amazon_creators_host: str = "https://creatorsapi.amazon"
    # Marketplaces supported by the account, e.g. "www.amazon.com,www.amazon.co.uk"
    amazon_creators_marketplaces: str = "www.amazon.com"

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
