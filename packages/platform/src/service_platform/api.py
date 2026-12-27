"""どのサービスの API も使う、入出力の型と FastAPI の設定。"""

from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict

from service_platform.problems import MEDIA_TYPE, ProblemBody, install_handlers


class Input(BaseModel):
    """入力の型。知らない項目と、型の違う値を誤りとする。"""

    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Output(BaseModel):
    """応答の型。"""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


PROBLEM_RESPONSE: dict[int | str, dict[str, Any]] = {
    "4XX": {
        "description": "エラー",
        "content": {MEDIA_TYPE: {"schema": {"$ref": "#/components/schemas/ProblemBody"}}},
    },
    "503": {
        "description": "要る接続先が止まっている",
        "content": {MEDIA_TYPE: {"schema": {"$ref": "#/components/schemas/ProblemBody"}}},
    },
}


def create_api(*, title: str, prefix: str, **options: Any) -> FastAPI:
    """エラーの形式と OpenAPI の場所をそろえた FastAPI を作る。"""
    app = FastAPI(
        title=title,
        version="1",
        openapi_url=f"{prefix}/openapi.json",
        docs_url=None,
        redoc_url=None,
        responses=PROBLEM_RESPONSE,
        separate_input_output_schemas=False,
        **options,
    )
    install_handlers(app)
    _document_problem(app)
    return app


def _document_problem(app: FastAPI) -> None:
    generate = app.openapi

    def openapi() -> dict[str, Any]:
        schema = generate()
        schemas = schema.setdefault("components", {}).setdefault("schemas", {})
        if "ProblemBody" not in schemas:
            body = ProblemBody.model_json_schema(ref_template="#/components/schemas/{model}")
            schemas.update(body.pop("$defs", {}))
            schemas["ProblemBody"] = body
            # FastAPI の既定の検証エラーの型は使わない
            for path in schema["paths"].values():
                for operation in path.values():
                    operation.get("responses", {}).pop("422", None)
            schemas.pop("HTTPValidationError", None)
            schemas.pop("ValidationError", None)
        return schema

    app.openapi = openapi  # type: ignore[method-assign]
