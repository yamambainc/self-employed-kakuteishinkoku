"""決算サービスのアプリケーション。"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from service_platform.api import create_api
from service_platform.objectstore import ObjectStore

from books.api import (
    adjustments,
    assets,
    closing,
    documents,
    exports,
    imports,
    journal,
    masters,
    receivables,
    reports,
    system,
    tax_rules,
    transactions,
    years,
)
from books.services import Services
from books.settings import Settings

PREFIX = "/api/books/v1"
ROUTERS = (
    years,
    masters,
    imports,
    transactions,
    journal,
    receivables,
    documents,
    assets,
    adjustments,
    closing,
    reports,
    tax_rules,
    system,
)


def create_app(
    settings: Settings, store: ObjectStore | None = None, *, is_scheduled: bool = False
) -> FastAPI:
    """store は、テストで保管場所を差し替えるときに渡す。is_scheduled では、毎月の処理も動かす。"""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        services = Services.create(settings, store)
        services.start()
        app.state.services = services
        if is_scheduled:
            services.monthly.start()
        yield
        services.stop()

    app = create_api(title="決算サービス", prefix=PREFIX, lifespan=lifespan)
    for module in ROUTERS:
        app.include_router(module.router, prefix=PREFIX)
    app.include_router(exports.router)
    return app
