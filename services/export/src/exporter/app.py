"""ZIP 出力のサービスのアプリケーション。"""

from collections.abc import Mapping
from typing import Literal

from export_contract import Service
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from service_platform.api import Output, create_api
from starlette.types import Receive, Scope, Send

from exporter.jobs import Job, Jobs
from exporter.settings import Settings
from exporter.sources import HttpSource, Source
from exporter.types import Export, ExportInput

PREFIX = "/api/export/v1"


class Health(Output):
    status: Literal["ok"]


class _Download(StreamingResponse):
    """どこで切れても、渡すのをやめたことを記録する。"""

    def __init__(self, job: Job) -> None:
        super().__init__(
            job.stream(),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{job.view.file_name}"',
                "Cache-Control": "private, no-store",
            },
        )
        self._job = job

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._job.finish()


def create_app(settings: Settings, sources: Mapping[Service, Source] | None = None) -> FastAPI:
    """sources は、テストで接続先を差し替えるときに渡す。"""
    jobs = Jobs(
        sources
        or {"books": HttpSource(settings.books_url), "filing": HttpSource(settings.filing_url)}
    )
    app = create_api(title="ZIP 出力サービス", prefix=PREFIX)

    @app.get(f"{PREFIX}/health", operation_id="getHealth", summary="起動の確認")
    def health() -> Health:
        return Health(status="ok")

    @app.post(
        f"{PREFIX}/exports", operation_id="createExport", summary="出力の準備", status_code=201
    )
    def create(body: ExportInput) -> Export:
        return jobs.create(body).view

    @app.get(f"{PREFIX}/exports/{{export_id}}", operation_id="getExport", summary="出力の状態")
    def show(export_id: str) -> Export:
        return jobs.find(export_id).view

    @app.get(
        f"{PREFIX}/exports/{{export_id}}/download",
        operation_id="downloadExport",
        summary="ZIP のダウンロード。1 つの出力で 1 回だけ使える",
        response_class=StreamingResponse,
        responses={200: {"content": {"application/zip": {}}}},
    )
    def download(export_id: str) -> StreamingResponse:
        job = jobs.find(export_id)
        job.begin()
        return _Download(job)

    return app
