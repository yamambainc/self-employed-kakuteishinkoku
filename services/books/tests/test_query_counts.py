"""件数が増えても、SQL の実行回数が増えないこと。時間は機械によって変わるので、回数で確かめる。"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from books.app import create_app
from books.settings import Settings
from conftest import SETTINGS, Api, MemoryStore
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine
from test_card_statements import bank, card

YEAR = "/fiscal-years/2026"
BULK = "/transactions/bulk-posting"
FEW, MANY = 12, 60


@contextmanager
def open_books(path: Path) -> Iterator[Api]:
    settings = Settings(
        database_path=path / "books.sqlite",
        backup_dir=path / "backup",
        s3_endpoint="http://127.0.0.1:1",
        s3_bucket="books",
        s3_access_key="",
        s3_secret_key="",
    )
    store = MemoryStore()
    with TestClient(create_app(settings, store)) as client:
        api = Api(client, settings, store)
        taxable = {
            "consumption_tax_method": "STANDARD",
            "tax_accounting": "EXCLUDED",
            "taxable_from": "2026-01-01",
            "base_period_sales_amount": 12_000_000,
        }
        body = {
            "year": 2026,
            "settings": {**SETTINGS, **taxable},
            "book_start_date": "2026-01-01",
        }
        api.post("/fiscal-years", body)
        source = {"name": "口座", "nature": "LEDGER", "ledger_account_code": "ordinary_deposit"}
        api.post("/import-sources", source)
        yield api


def statement(count: int) -> bytes:
    """同じ店の支払い。経過措置の割合が変わる日をまたぐ。"""
    days = sorted(f"2026{i * 12 // count + 1:02}{i % 28 + 1:02}" for i in range(count))
    lines = [(day, card("カクウ　ブング", f"{i:06}"), -1100) for i, day in enumerate(days)]
    return bank(*lines, ("20270105", "", 1))


def upload(api: Api, count: int) -> Any:
    source_id = api.get("/import-sources")["items"][0]["id"]
    return api.upload(statement(count), source_id=source_id)


def post_all(api: Api) -> None:
    [found] = api.get("/transaction-groups")["items"]
    items = api.get(
        "/transaction-groups/transactions", **{k: found[k] for k in ("by", "name", "direction")}
    )["items"]
    api.post(BULK, {"transaction_ids": [x["id"] for x in items], "account_code": "supplies"})


def queries(run: Callable[[], object]) -> int:
    count = 0

    def add(*_: object) -> None:
        nonlocal count
        count += 1

    event.listen(Engine, "before_cursor_execute", add)
    try:
        run()
    finally:
        event.remove(Engine, "before_cursor_execute", add)
    return count


def measure(tmp_path: Path, prepare: Callable[[Api, int], object], run: Callable[..., Any]) -> Any:
    """FEW 件と MANY 件での、run の SQL の回数。"""
    found = []
    for count in (FEW, MANY):
        with open_books(tmp_path / str(count)) as api:
            prepare(api, count)
            found.append(queries(lambda api=api, count=count: run(api, count)))  # type: ignore[misc]
    return found


def test_import(tmp_path: Path) -> None:
    few, many = measure(tmp_path, lambda *_: None, upload)
    assert few == many


def posted(api: Api, count: int) -> None:
    upload(api, count)
    post_all(api)
    api.answer_all()


@pytest.mark.parametrize("path", ["consumption-tax", "closing-check", "trial-snapshot"])
def test_closing(tmp_path: Path, path: str) -> None:
    few, many = measure(tmp_path, posted, lambda api, _: api.get(f"{YEAR}/{path}"))
    assert few == many


def test_group_of_transactions(tmp_path: Path) -> None:
    def show(api: Api, _: int) -> None:
        [found] = api.get("/transaction-groups")["items"]
        params = {k: found[k] for k in ("by", "name", "direction")}
        api.get("/transaction-groups/transactions", **params)

    few, many = measure(tmp_path, upload, show)
    assert few == many


def test_bulk_posting(tmp_path: Path) -> None:
    """仕訳の登録だけが、件数に比例する。"""
    few, many = measure(tmp_path, upload, lambda api, _: post_all(api))
    # 仕訳、仕訳の行、最後の番号、確定、取引との対応
    assert many - few == 5 * (MANY - FEW)


def accruals_and_payments(api: Api, count: int) -> None:
    """取引から作った仕訳と、計上と、その支払い。"""
    posted(api, count // 2)
    for _ in range(count // 4):
        accrual = api.entry("supplies", "accrued_liabilities", 1100, "2026-04-10")
        line = next(x for x in accrual["lines"] if x["side"] == "CREDIT")
        debit = {"side": "DEBIT", "account_code": "accrued_liabilities", "amount": 1100}
        lines = [
            {**debit, "settles_line_id": line["id"]},
            {"side": "CREDIT", "account_code": "cash", "amount": 1100},
        ]
        api.post("/journal-entries", {"entry_date": "2026-04-11", "lines": lines})


@pytest.mark.parametrize(("path", "per_entry"), [("/check", 0), ("", 4)])
def test_bulk_reversal(tmp_path: Path, path: str, per_entry: int) -> None:
    """反対仕訳の登録だけが、件数に比例する。"""
    bodies: dict[int, Any] = {}

    def prepare(api: Api, count: int) -> None:
        accruals_and_payments(api, count)
        found = [x["id"] for x in api.get("/journal-entries", limit=200)["items"]]
        assert len(found) == count
        bodies[count] = {"entry_ids": found, **({} if path else {"reason": "二重の計上"})}

    def run(api: Api, count: int) -> None:
        found = api.post(f"/journal-entries/bulk-reversal{path}", bodies[count])
        assert found["transaction_count"] == count // 2

    few, many = measure(tmp_path, prepare, run)
    # 仕訳、仕訳の行、最後の番号、確定
    assert many - few == per_entry * (MANY - FEW)


def test_automatic_posting(tmp_path: Path) -> None:
    def add_rule(api: Api, _: int) -> None:
        body = {
            "name": "文具",
            "counterparty_pattern": "カクウブング",
            "account_code": "supplies",
            "auto_post": True,
        }
        api.post("/posting-rules", body)

    def run(api: Api, count: int) -> None:
        assert upload(api, count)["auto_posted_count"] == count

    few, many = measure(tmp_path, add_rule, run)
    # 登録に加えて、1 件ごとに、途中まで戻せる印を付け、固定資産かもしれない経費かを調べる。
    # 取込は、確かめるときと登録するときの 2 回行う
    assert many - few <= 2 * 9 * (MANY - FEW)
