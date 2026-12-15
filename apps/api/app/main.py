from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import barista, customer, dev, merchant, platform, webhook
from app.config import Settings, get_settings
from app.errors import register_exception_handlers
from app.services.bot import sync_telegram_bot_commands


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        token = cfg.telegram_bot_token
        if token and "TEST_BOT_TOKEN" not in token:
            await sync_telegram_bot_commands(token)
        yield

    app = FastAPI(title="StampingBot API", version="0.1.0", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_exception_handlers(app)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    api_prefix = "/api/v1"
    app.include_router(customer.router, prefix=api_prefix)
    app.include_router(barista.router, prefix=api_prefix)
    app.include_router(merchant.router, prefix=api_prefix)
    app.include_router(platform.router, prefix=api_prefix)
    app.include_router(webhook.router, prefix=api_prefix)

    # Strictly mount dev mock endpoint ONLY in development mode
    if cfg.env == "development":
        app.include_router(dev.router, prefix=api_prefix)

    return app


app = create_app()
