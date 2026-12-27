"""入力の誤りの文。"""

from typing import Annotated, Any, Literal

import pytest
from fastapi.testclient import TestClient
from pydantic import Field
from service_platform.api import Input, create_api
from service_platform.problems import text_pattern


class Body(Input):
    name: str = Field(default="x", min_length=1, max_length=3)
    code: Annotated[str, text_pattern(r"^[0-9]{3}$", "3 桁の数字で入力してください")] = "123"
    other: str = Field(default="a", pattern="^a$")
    amount: int = Field(default=1, gt=0, le=1000)
    kind: Literal["A", "B"] = "A"


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        ({"name": ""}, "必須です"),
        ({"name": "xxxx"}, "3 文字までにしてください"),
        ({"code": "12"}, "3 桁の数字で入力してください"),
        ({"other": "b"}, "形式が正しくありません"),
        ({"amount": 0}, "0 より大きくしてください"),
        ({"amount": 1001}, "1,000 以下にしてください"),
        ({"amount": "1"}, "整数で入力してください"),
        ({"kind": "C"}, "選択肢から選んでください"),
        ({"unknown": 1}, "使えない項目です"),
    ],
)
def test_messages_are_in_japanese(body: dict[str, Any], detail: str) -> None:
    app = create_api(title="test", prefix="")

    @app.post("/")
    def post(body: Body) -> None: ...

    response = TestClient(app).post("/", json=body)
    assert response.status_code == 400
    [error] = response.json()["errors"]
    assert error == {"pointer": f"/{next(iter(body))}", "detail": detail}
