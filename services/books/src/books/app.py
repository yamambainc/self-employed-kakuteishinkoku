"""決算サービスのアプリケーション。"""

from fastapi import FastAPI
from service_platform.api import create_api

from books.api import health
from books.settings import Settings

PREFIX = "/api/books/v1"


def create_app(settings: Settings) -> FastAPI:
    app = create_api(title="決算サービス", prefix=PREFIX)
    app.state.settings = settings
    app.include_router(health.router, prefix=PREFIX)
    return app
