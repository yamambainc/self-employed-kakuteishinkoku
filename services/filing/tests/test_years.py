"""年分と設定、確認。"""

from typing import Any

import pytest
from filing.usecase.values import has_my_number

CONFIRM = "/filing-years/2026/confirmations"


def codes(result: Any) -> dict[str, Any]:
    return {i["code"]: i["answer"] for i in result["items"]}


def test_next_year_copies_settings_and_asks_to_check_them(api: Any) -> None:
    settings = {"electronic_books": "SUPERIOR", "income_kinds": ["SALARY", "DIVIDEND"]}
    api.put("/filing-years/2026/settings", settings)
    made = api.post("/filing-years", {"year": 2027})
    assert made["settings"] == {
        "electronic_books": "SUPERIOR",
        "income_kinds": ["DIVIDEND", "SALARY"],
    }
    assert "COPIED_SETTINGS" in codes(api.get("/filing-years/2027/confirmations"))
    assert "COPIED_SETTINGS" not in codes(api.get(CONFIRM))
    assert api.post("/filing-years", {"year": 2027}, 409)["code"] == "year_exists"


def test_changing_electronic_books_asks_again(api: Any) -> None:
    api.put("/filing-years/2026/settings", {"electronic_books": "SUPERIOR"})
    api.post(CONFIRM, {"code": "ELECTRONIC_BOOKS_KEPT", "answer": "YES"})
    api.post(CONFIRM, {"code": "UNSUPPORTED_INCOME", "answer": "NONE"})
    api.put("/filing-years/2026/settings", {"electronic_books": "SEAMLESS"})
    answers = codes(api.get(CONFIRM))
    assert answers["ELECTRONIC_BOOKS_KEPT"] is None
    assert answers["UNSUPPORTED_INCOME"] == "NONE"


@pytest.mark.parametrize(
    ("code", "answer"), [("UNSUPPORTED_INCOME", "YES"), ("ELECTRONIC_BOOKS_KEPT", "NONE")]
)
def test_answer_must_fit_the_question(api: Any, code: str, answer: str) -> None:
    assert (
        api.post(CONFIRM, {"code": code, "answer": answer}, 422)["code"] == "invalid_confirmation"
    )


def test_an_existing_unsupported_item_blocks(api: Any) -> None:
    items = api.post(CONFIRM, {"code": "UNSUPPORTED_INCOME", "answer": "EXISTS"})["items"]
    blocking = {i["code"]: i["is_blocking"] for i in items}
    assert blocking["UNSUPPORTED_INCOME"]


@pytest.mark.parametrize(
    "text",
    ["123456789012", "番号は1234 5678 9012です", "１２３４－５６７８－９０１２", "1234‒5678‒9012"],
)
def test_my_number_is_found(text: str) -> None:
    assert has_my_number(text)


@pytest.mark.parametrize("text", ["12345678901", "1234567890123", "T1234567890123", "03-1234-5678"])
def test_other_numbers_are_not_my_number(text: str) -> None:
    assert not has_my_number(text)
