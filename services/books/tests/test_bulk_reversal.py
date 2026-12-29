"""選んだ仕訳を、まとめて取り消す。"""

from typing import Any

import pytest
from conftest import SETTINGS, Api
from test_card_statements import bank, card

PATH = "/journal-entries/bulk-reversal"
REASON = "二重の計上"
DAY = "2026-04-10"


def _new(api: Api, debit: str = "supplies", credit: str = "cash", amount: int = 1000) -> str:
    return str(api.entry(debit, credit, amount, DAY)["id"])


def _get(api: Api, entry_id: str) -> Any:
    return api.get(f"/journal-entries/{entry_id}")


def _reverse(api: Api, *entry_ids: str, expect: int | None = None) -> Any:
    return api.post(PATH, {"entry_ids": entry_ids, "reason": REASON}, expect)


def _check(api: Api, *entry_ids: str) -> tuple[dict[str, str], int]:
    """仕訳ごとの取り消せない理由と、未仕訳に戻る取引の数。"""
    found = api.post(f"{PATH}/check", {"entry_ids": entry_ids})
    return {x["entry_id"]: x["code"] for x in found["obstacles"]}, found["transaction_count"]


def _accrual(api: Api) -> str:
    return _new(api, credit="accrued_liabilities")


def _payment(api: Api, accrual_id: str, credit: str = "cash", day: str = DAY) -> str:
    """accrual_id の計上の支払い。"""
    line = next(x for x in _get(api, accrual_id)["lines"] if x["side"] == "CREDIT")
    lines = [
        {
            "side": "DEBIT",
            "account_code": line["account_code"],
            "amount": line["amount"],
            "settles_line_id": line["id"],
        },
        {"side": "CREDIT", "account_code": credit, "amount": line["amount"]},
    ]
    return str(api.post("/journal-entries", {"entry_date": day, "lines": lines})["id"])


def _posted(api: Api) -> list[str]:
    """2 件の取引から作った仕訳。"""
    source = {"name": "口座", "nature": "LEDGER", "ledger_account_code": "ordinary_deposit"}
    source_id = api.post("/import-sources", source)["id"]
    lines = [(f"2026040{i}", card("カクウ　ブング", f"10000{i}"), -100 * i) for i in (1, 2)]
    api.upload(bank(*lines), source_id=source_id)
    found = [x["id"] for x in api.get("/transactions")["items"]]
    body = {"transaction_ids": found, "account_code": "supplies"}
    return [x["entry"]["id"] for x in api.post("/transactions/bulk-posting", body)["items"]]


def test_result_is_the_same_as_reversing_one_by_one(api: Api) -> None:
    one, first, second = (_new(api, amount=1100) for _ in range(3))
    api.post(f"/journal-entries/{one}/reverse", {"reason": REASON})
    # 選んだ順でなく、帳簿の順に番号を付ける。同じ ID は 1 件とする
    result = _reverse(api, second, first, second)
    assert result == {"reversed_count": 2, "transaction_count": 0}

    def reversal(entry_id: str) -> Any:
        made = _get(api, _get(api, entry_id)["reversed_by"]["id"])
        assert made["reverses"]["id"] == entry_id
        return made

    def content(entry: Any) -> Any:
        lines = [{k: v for k, v in x.items() if k != "id"} for x in entry["lines"]]
        own = ("id", "entry_no", "posted_at", "reverses")
        return {**{k: v for k, v in entry.items() if k not in own}, "lines": lines}

    expected, reversals = reversal(one), [reversal(x) for x in (first, second)]
    assert expected["reason"] == REASON
    assert [content(x) for x in reversals] == [content(expected)] * 2
    assert [x["entry_no"] for x in reversals] == [5, 6]
    assert api.get("/journal-entries", effective_only=True)["total"] == 0


def test_transactions_return_to_unposted(api: Api) -> None:
    entries = _posted(api)
    other = _new(api)
    assert api.get("/transactions")["counts"] == {"unposted": 0, "posted": 2}
    assert _check(api, other, *entries) == ({}, 2)
    assert _reverse(api, other, *entries) == {"reversed_count": 3, "transaction_count": 2}
    assert api.get("/transactions")["counts"] == {"unposted": 2, "posted": 0}


def test_one_obstacle_stops_everything(api: Api) -> None:
    """取り消せない仕訳を、全部、1 件ずつ取り消すときと同じ理由で示す。"""
    entries = _posted(api)
    done = _new(api)
    reversal = api.post(f"/journal-entries/{done}/reverse", {"reason": "x"})["id"]
    partner = api.post("/partners", {"name": "架空商事"})["id"]
    invoice = api.post(
        "/invoices",
        {
            "partner_id": partner,
            "accrual_date": DAY,
            "total_amount": 110_000,
            "sales_lines": [{"account_code": "sales", "amount": 110_000}],
        },
    )
    managed = next(
        x["id"] for x in api.get("/journal-entries", limit=200)["items"] if x["managed_by"]
    )
    accrual = _accrual(api)
    payment = _payment(api, accrual)
    before = api.get("/journal-entries")["total"]

    wanted = {
        done: "already_reversed",
        reversal: "already_reversed",
        managed: "managed_entry",
        accrual: "has_settlements",
    }
    selected = [*entries, *wanted]
    # 未仕訳に戻る件数には、取り消せる仕訳の分だけを数える
    assert _check(api, *selected) == (wanted, 2)
    problem = _reverse(api, *selected, expect=409)
    assert problem["code"] == "bulk_not_possible"
    found = {x["entry_id"]: x for x in problem["entries"]}
    assert {k: x["code"] for k, x in found.items()} == wanted
    assert found[managed]["managed_by"] == f"/invoices/{invoice['id']}"
    assert [x["id"] for x in found[accrual]["payments"]] == [payment]
    for entry_id, x in found.items():
        single = api.post(f"/journal-entries/{entry_id}/reverse", {"reason": "x"}, 409)
        assert (single["code"], single["title"]) == (x["code"], x["message"])

    assert api.get("/journal-entries")["total"] == before
    assert api.get("/transactions")["counts"] == {"unposted": 0, "posted": 2}
    _reverse(api, *entries)


@pytest.mark.parametrize("is_payment_first", [True, False])
def test_accrual_and_its_payment_together(api: Api, is_payment_first: bool) -> None:
    accrual = _accrual(api)
    payment = _payment(api, accrual)
    pair = [payment, accrual] if is_payment_first else [accrual, payment]
    assert _check(api, *pair) == ({}, 0)
    _reverse(api, *pair)
    assert all(_get(api, x)["reversed_by"] for x in pair)
    assert api.get("/open-liabilities")["items"] == []


def test_accrual_stays_when_its_payment_cannot_be_reversed(api: Api) -> None:
    """支払いの支払いが残ると、間の支払いも、もとの計上も取り消せない。"""
    accrual = _accrual(api)
    middle = _payment(api, accrual, credit="accounts_payable")
    last = _payment(api, middle)
    assert _check(api, accrual) == ({accrual: "has_settlements"}, 0)
    assert _check(api, accrual, middle)[0] == dict.fromkeys((accrual, middle), "has_settlements")
    assert _check(api, accrual, middle, last)[0] == {}
    api.post(f"/journal-entries/{last}/reverse", {"reason": "x"})
    assert _check(api, accrual, middle)[0] == {}


def test_closed_year_is_left_out(api: Api) -> None:
    api.answer_all()
    old = _new(api)
    api.close()
    api.post("/fiscal-years", {"year": 2027, "settings": SETTINGS})
    new = api.entry("supplies", "cash", 1, "2027-01-10")["id"]
    assert _check(api, old, new) == ({old: "year_closed"}, 0)
    assert [x["code"] for x in _reverse(api, old, new, expect=409)["entries"]] == ["year_closed"]
    assert _get(api, new)["reversed_by"] is None
    _reverse(api, new)


def test_invalid_requests(api: Api) -> None:
    entry = _new(api)
    assert _reverse(api, entry, "unknown", expect=404)["code"] == "not_found"
    for body in ({"entry_ids": [entry]}, {"entry_ids": [entry], "reason": ""}):
        assert api.post(PATH, body, 400)["errors"][0]["pointer"] == "/reason"
    assert _reverse(api, expect=400)["errors"][0]["pointer"] == "/entry_ids"
    assert _get(api, entry)["reversed_by"] is None
