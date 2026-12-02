import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.routers import (
    admin,
    books,
    categories,
    checkout,
    cover_import,
    memberships,
    orders,
    webhooks,
)
from app.services.cover_import.http import close_client

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Start nothing. Any background work is started by `python -m app.worker`.

    This used to resume interrupted jobs, start a watchdog and launch a cover
    sync on every boot — which meant a developer's laptop, a staging deploy, or
    a second API instance would write to production job rows and rewrite cover
    data. Startup is now inert: the API serves requests and nothing else.

    The cover-import **manager** is still created here (without recovery or a
    watchdog) because the admin dashboard's request handlers need it. Creating
    it opens no DB connection and performs no writes; jobs only start when an
    operator calls the start endpoint or runs the worker.
    """
    manager = None
    if settings.supabase_url and settings.supabase_service_role_key:
        try:
            manager = cover_import.init_manager()
        except Exception as exc:  # noqa: BLE001 — never block API startup
            logger.warning("cover import manager unavailable: %s", exc)

    logger.info(
        "API started — background workers NOT started here. "
        "Run `python -m app.worker` to start them (see docs/background-workers.md)."
    )
    yield

    # Only release resources this process actually created. `shutdown()` would
    # mark running jobs as interrupted, so it is deliberately NOT called: this
    # process never started a job, therefore it has none to interrupt.
    if manager is not None:
        await close_client()


app = FastAPI(
    title="Allied Book Company API",
    description="Business logic, Stripe checkout, and protected order routes.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(books.router, prefix="/books", tags=["books"])
app.include_router(categories.router, prefix="/categories", tags=["categories"])
app.include_router(checkout.router, prefix="/cart", tags=["cart"])
app.include_router(orders.router, prefix="/orders", tags=["orders"])
app.include_router(memberships.router, prefix="/memberships", tags=["memberships"])
app.include_router(webhooks.router, prefix="/webhooks", tags=["webhooks"])
app.include_router(admin.router, prefix="/admin", tags=["admin"])
app.include_router(cover_import.router, prefix="/admin", tags=["cover-import"])


@app.get("/health")
def health():
    return {"status": "ok", "service": "allied-book-company"}
