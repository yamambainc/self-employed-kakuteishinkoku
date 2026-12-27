"""RFC 9457 の形式のエラー。"""

import logging
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)

MEDIA_TYPE = "application/problem+json"


class ProblemItem(BaseModel):
    pointer: str
    detail: str


class ProblemBody(BaseModel):
    """エラーの応答。項目を足す API は、足した項目も同じ階層に入れる。"""

    model_config = ConfigDict(extra="allow")

    type: str
    title: str
    status: int
    code: str
    errors: list[ProblemItem] = []


class Problem(Exception):
    """API のエラーになる例外。"""

    def __init__(
        self,
        status: int,
        code: str,
        title: str,
        errors: Sequence[tuple[str, str]] = (),
        **extra: Any,
    ) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.title = title
        self.errors = list(errors)
        self.extra = extra


def not_found(what: str) -> Problem:
    return Problem(HTTPStatus.NOT_FOUND, "not_found", f"{what}がありません")


def conflict(code: str, title: str, **extra: Any) -> Problem:
    return Problem(HTTPStatus.CONFLICT, code, title, **extra)


def unprocessable(
    code: str, title: str, errors: Sequence[tuple[str, str]] = (), **extra: Any
) -> Problem:
    return Problem(HTTPStatus.UNPROCESSABLE_ENTITY, code, title, errors, **extra)


@contextmanager
def errors_under(pointer: str) -> Iterator[None]:
    """要求の一部として受け取った値を調べるとき、誤りの位置を要求の全体から見た位置にする。"""
    try:
        yield
    except Problem as problem:
        problem.errors = [(pointer + p, detail) for p, detail in problem.errors]
        raise


def _response(problem: Problem) -> JSONResponse:
    return JSONResponse(
        {
            "type": f"/problems/{problem.code.replace('_', '-')}",
            "title": problem.title,
            "status": problem.status,
            "code": problem.code,
            "errors": [{"pointer": p, "detail": d} for p, d in problem.errors],
            **problem.extra,
        },
        status_code=problem.status,
        media_type=MEDIA_TYPE,
    )


# 入力の値はログにも応答にも出さず、位置と理由だけを返す
def _pointer(loc: Sequence[int | str]) -> str:
    parts = loc[1:] if loc and loc[0] == "body" else loc
    return "/" + "/".join(str(p) for p in parts)


def install_handlers(app: FastAPI) -> None:
    @app.exception_handler(Problem)
    def handle_problem(_request: Request, error: Problem) -> JSONResponse:
        return _response(error)

    @app.exception_handler(RequestValidationError)
    def handle_validation(_request: Request, error: RequestValidationError) -> JSONResponse:
        items = [
            (_pointer(e["loc"]), str(e["msg"]).removeprefix("Value error, "))
            for e in error.errors()
        ]
        return _response(
            Problem(
                HTTPStatus.BAD_REQUEST, "invalid_request", "入力の形式が正しくありません", items
            )
        )

    @app.exception_handler(HTTPException)
    def handle_http(_request: Request, error: HTTPException) -> JSONResponse:
        codes: Mapping[int, tuple[str, str]] = {
            404: ("not_found", "見つかりません"),
            405: ("method_not_allowed", "この操作はできません"),
        }
        code, title = codes.get(error.status_code, ("http_error", "要求を処理できません"))
        response = _response(Problem(error.status_code, code, title))
        if error.headers:
            response.headers.update(error.headers)
        return response

    app.add_middleware(UnexpectedErrors)


class UnexpectedErrors:
    """想定外の例外を、ここで止める。

    Starlette は、Exception のハンドラを通した後にも例外を投げ直し、uvicorn が traceback を
    ログに出す。例外の文には帳簿の値が入りうるので、型の名前だけを記録する。
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        started = False

        async def track(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self._app(scope, receive, track)
        except Exception as error:
            logger.error("unexpected error: %s", type(error).__name__)
            if not started:
                problem = Problem(
                    HTTPStatus.INTERNAL_SERVER_ERROR, "internal_error", "処理に失敗しました"
                )
                await _response(problem)(scope, receive, send)
