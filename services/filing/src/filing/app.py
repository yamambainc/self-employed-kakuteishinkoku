"""申告サービスのアプリケーション。"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from service_platform.api import create_api
from service_platform.objectstore import ObjectStore

from filing.api import closings, documents, finalization, inputs, system, tax_rules, years
from filing.books_client import BooksClient
from filing.forms import definition
from filing.services import Services
from filing.settings import Settings

PREFIX = "/api/filing/v1"
ROUTERS = (years, closings, inputs, documents, finalization, tax_rules, system)


def create_app(
    settings: Settings, store: ObjectStore | None = None, books: BooksClient | None = None
) -> FastAPI:
    """store と books は、テストで接続先を差し替えるときに渡す。"""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        services = Services.create(settings, store, books)
        services.start()
        app.state.services = services
        yield
        services.stop()

    # 様式の定義の誤りは、起動のときに見つける
    definition.load()
    app = create_api(title="申告サービス", prefix=PREFIX, lifespan=lifespan)
    for module in ROUTERS:
        app.include_router(module.router, prefix=PREFIX)
    return app
