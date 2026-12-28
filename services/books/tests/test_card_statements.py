"""GMO あおぞらの通常の CSV、デビットの利用明細と、承認番号による結び付け。"""

import csv
import io
from pathlib import Path
from typing import Any

import pytest
from conftest import SYNTHETIC, Api

HEADER = ("日付", "摘要", "入金金額", "出金金額", "残高", "メモ")
DEBIT = (
    "利用日", "利用内容", "金額", "現地通貨(額)", "通貨コード", "円換算レート", "ATM手数料",
    "承認番号", "ステータス",
)  # fmt: skip


def table(header: tuple[str, ...], *rows: tuple[Any, ...]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writerows([header, *rows])
    return out.getvalue().encode("cp932")


def bank(*rows: tuple[str, str, int], opening: int = 100_000) -> bytes:
    """古い順に書いた (日付, 摘要, 入出金の額) から、通常の CSV を作る。"""
    balance, found = opening, []
    for day, text, amount in rows:
        balance += amount
        paid = (amount, "") if amount > 0 else ("", -amount)
        found.append((day, text, *paid, balance, ""))
    return table(HEADER, *found[::-1])


def debit(*rows: tuple[str, str, int, str, str]) -> bytes:
    return table(
        DEBIT, *((d, shop, n, f"{n}.0", "", "", "", no, state) for d, shop, n, no, state in rows)
    )


def card(shop: str, no: str, kind: str = "利用") -> str:
    return f"Visaデビット{kind} {shop} 承認番号：{no} TID：000000000000001"


def read(name: str) -> bytes:
    return (Path(SYNTHETIC) / name).read_bytes()


ZENGIN, PLAIN, CARD = (f"gmo_aozora_{n}2026-04_05.csv" for n in ("", "csv_", "debit_"))


@pytest.fixture
def account(api: Api) -> Any:
    """口座番号の無い形式だけで登録した口座と、そのカード。"""
    made = api.post(
        "/import-sources",
        {"name": "口座", "nature": "LEDGER", "ledger_account_code": "ordinary_deposit"},
    )
    detail = api.post(
        "/import-sources",
        {"name": "カード", "nature": "DETAIL", "parent_source_id": made["id"]},
    )
    return {"bank": made["id"], "card": detail["id"]}


def lines(api: Api, **query: Any) -> list[Any]:
    found = api.get("/source-lines", limit=200, **query)["items"]
    assert isinstance(found, list)
    return found


def comparable(api: Api) -> list[tuple[Any, ...]]:
    names = ("line_date", "direction", "amount", "balance_amount", "kind_code", "description",
             "approval_no", "source_name", "is_auto_linked")  # fmt: skip
    return sorted(tuple(str(x[n]) for n in names) for x in lines(api))


def test_any_order_gives_the_same_lines(api: Api, account: Any) -> None:
    results = {}
    for name, target in ((PLAIN, "bank"), (CARD, "card"), (ZENGIN, "bank")):
        results[name] = api.upload(read(name), source_id=account[target])
    assert (results[PLAIN]["new_count"], results[PLAIN]["checks"]) == (11, ["BALANCE"])
    assert (results[CARD]["new_count"], results[CARD]["auto_linked_count"]) == (4, 4)
    assert (results[ZENGIN]["new_count"], results[ZENGIN]["duplicate_count"]) == (0, 11)
    # 全銀協形式で分かった口座番号を、取込元に入れる
    source = next(s for s in api.get("/import-sources")["items"] if s["id"] == account["bank"])
    assert source["account_label"] == "999"
    found = comparable(api)
    assert len(found) == 15
    foreign = next(x for x in lines(api) if x["original_currency"])
    assert (foreign["original_amount"], foreign["original_currency"]) == ("28.80", "USD")


def test_plain_file_fills_names_without_changing_entries(api: Api, source: Any) -> None:
    """全銀協形式で仕訳まで済んだ帳簿に、通常の CSV とカードの明細を足す。"""
    api.upload(read(ZENGIN))
    target = next(t for t in api.get("/transactions")["items"] if t["amount"] == 5500)
    entry = {
        "entry_date": target["line_date"],
        "lines": [
            {"side": "DEBIT", "account_code": "supplies", "amount": 5500},
            {"side": "CREDIT", "account_code": "ordinary_deposit", "amount": 5500},
        ],
    }
    api.post(f"/transactions/{target['id']}/posting", {"entry": entry})
    api.post(
        "/posting-rules",
        {"name": "本", "counterparty_pattern": "KAKUBOOKS", "account_code": "books",
         "auto_post": True},
    )  # fmt: skip
    before = api.get("/journal-entries")["items"]
    result = api.upload(read(PLAIN), source_id=source["id"])
    assert (result["new_count"], result["duplicate_count"]) == (0, 11)
    assert result["filled_count"] > 0
    # 店名が分かった未仕訳の取引には、ルールを使う
    assert result["auto_posted_count"] == 2
    after = {e["id"]: e for e in api.get("/journal-entries")["items"]}
    assert all(after[e["id"]] == e for e in before)
    assert api.get(f"/transactions/{target['id']}")["counterparty"] == "カクウ　ブング"
    names = {x["counterparty"] for x in lines(api) if x["amount"] == 60000}
    # もとからあった振込の名前は変えない
    assert names == {"ｶｸｳﾌﾄﾞｳｻﾝ(ﾕ"}


def test_source_must_be_chosen_and_the_same_account_comes_first(api: Api, source: Any) -> None:
    api.upload(read(ZENGIN))
    other = api.post(
        "/import-sources",
        {"name": "あ", "nature": "LEDGER", "ledger_account_code": "checking_deposit"},
    )
    problem = api.upload(read(PLAIN), 422)
    assert problem["code"] == "source_required"
    assert problem["candidates"] == [
        {"source_id": source["id"], "same_count": 11},
        {"source_id": other["id"], "same_count": 0},
    ]
    assert problem["detected"]["nature"] == "LEDGER"
    problem = api.upload(read(CARD), 422, source_id=source["id"])
    assert problem["code"] == "source_nature_mismatch"


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda rows: rows[2].__setitem__(4, "1"), "残高"),
        (lambda rows: rows[2].__setitem__(0, "20260231"), "日付"),
        (lambda rows: rows[2].__setitem__(2, "1"), "どちらか"),
        (lambda rows: rows.pop(3), "残高"),
        (lambda rows: rows[2].pop(), "項目の数"),
    ],
)
def test_broken_plain_file_is_rejected(
    api: Api, account: Any, edit: Any, change: Any, reason: str
) -> None:
    broken = edit(read(PLAIN), change)
    problem = api.upload(broken, 422, source_id=account["bank"])
    assert problem["code"] == "invalid_file"
    assert reason in problem["errors"][0]["detail"]


# 期間の無いファイル


def test_quiet_days_between_files_are_not_missing(api: Api, account: Any) -> None:
    """明細の無い日が挟まっても、残高がつながれば抜けとみなさない。"""
    first = bank(("20260405", "普通預金", 100), ("20260428", "普通預金", 200))
    later = bank(("20260511", "普通預金", 300), ("20260530", "普通預金", 5), opening=100_300)
    api.upload(first, source_id=account["bank"])
    assert api.upload(later, source_id=account["bank"])["missing_periods"] == []
    # 残高がつながらなければ、間の明細が足りない
    last = bank(("20260710", "普通預金", 1), ("20260712", "普通預金", 1), opening=999)
    gaps = api.upload(last, source_id=account["bank"])["missing_periods"]
    assert gaps == [{"from": "2026-05-30", "to": "2026-07-09"}]


GAPS = "/fiscal-years/2026/statement-gaps"


def _opening(api: Api, amount: int) -> None:
    lines = [{"account_code": "ordinary_deposit", "amount": amount}]
    api.put("/fiscal-years/2026/opening-balances", {"lines": lines})


def test_days_before_the_first_line_follow_the_opening_balance(api: Api, account: Any) -> None:
    """期首残高と、最初の明細の前の残高が同じなら、年の始めに明細は無かった。"""
    api.upload(
        bank(("20260105", "普通預金", 100), ("20260201", "普通預金", 5)), source_id=account["bank"]
    )
    start, _ = api.get(GAPS)["items"]
    assert (start["from"], start["to"], start["confirm_amount"]) == (
        "2026-01-01",
        "2026-01-04",
        None,
    )
    assert "期首残高は 0 円、最初の明細の前の残高は 100,000 円" in start["message"]
    _opening(api, 100_000)
    [end] = api.get(GAPS)["items"]
    assert end["from"] == "2026-02-01"
    assert api.get("/import-sources")["items"][0]["missing_periods"][0]["from"] == "2026-02-01"


def test_quiet_year_end_is_confirmed_at_once(api: Api, account: Any) -> None:
    _opening(api, 100_000)
    api.upload(
        bank(("20260105", "普通預金", 100), ("20260201", "普通預金", 5)), source_id=account["bank"]
    )
    [end] = api.get(GAPS)["items"]
    assert (end["to"], end["confirm_amount"]) == ("2026-12-31", 100_105)
    path = f"/import-sources/{end['source_id']}/balance-confirmations"
    api.post(path, {"covered_from": end["from"], "as_of": end["to"], "amount": 100_105})
    assert api.get(GAPS)["items"] == []
    checks = {x["code"]: x["status"] for x in api.get("/fiscal-years/2026/closing-check")["items"]}
    assert checks["missing_statement_periods"] == checks["balance_not_confirmed"] == "OK"


def test_later_statement_overrides_the_confirmation(api: Api, account: Any) -> None:
    """取引が無かったと確かめた後に、残高のつながらない明細を取り込むと、抜けとして示す。"""
    _opening(api, 100_000)
    api.upload(
        bank(("20260105", "普通預金", 100), ("20260201", "普通預金", 5)), source_id=account["bank"]
    )
    [end] = api.get(GAPS)["items"]
    path = f"/import-sources/{end['source_id']}/balance-confirmations"
    api.post(path, {"covered_from": end["from"], "as_of": end["to"], "amount": 100_105})
    later = bank(("20270110", "普通預金", 1), ("20270112", "普通預金", 1), opening=80_000)
    api.upload(later, source_id=account["bank"])
    [gap] = api.get(GAPS)["items"]
    assert (gap["from"], gap["to"]) == ("2026-02-01", "2026-12-31")
    assert (gap["confirm_amount"], gap["can_confirm"]) == (None, False)
    assert gap["message"].startswith("残高を確かめた期間ですが、前の残高 100,105 円と、2027-01-10")
    assert "80,000 円が違います" in gap["message"]
    checks = {x["code"]: x["status"] for x in api.get("/fiscal-years/2026/closing-check")["items"]}
    assert checks["missing_statement_periods"] == "BLOCKER"
    # 抜けていた明細を取り込むと、残高がつながる
    missing = bank(("20261220", "普通預金", -20_105), opening=100_105)
    api.upload(missing, source_id=account["bank"])
    assert api.get(GAPS)["items"] == []


def test_later_statement_agrees_with_the_confirmation(api: Api, account: Any) -> None:
    _opening(api, 100_000)
    api.upload(
        bank(("20260105", "普通預金", 100), ("20260201", "普通預金", 5)), source_id=account["bank"]
    )
    [end] = api.get(GAPS)["items"]
    path = f"/import-sources/{end['source_id']}/balance-confirmations"
    api.post(path, {"covered_from": end["from"], "as_of": end["to"], "amount": 100_105})
    later = bank(("20270110", "普通預金", 1), opening=100_105)
    assert api.upload(later, source_id=account["bank"])["missing_periods"] == []
    assert api.get(GAPS)["items"] == []


# 承認番号による結び付け


def test_reused_approval_number_is_not_linked_by_itself(api: Api, account: Any) -> None:
    api.upload(
        bank(
            ("20260410", card("架空商店", "200001"), -1000),
            ("20260411", card("架空商店", "200001"), -1000),
            # 同じ番号でも、額が違えば 1 つに決まる
            ("20260412", card("架空書店", "200002"), -700),
            ("20260413", card("架空書店", "200002"), -800),
        ),
        source_id=account["bank"],
    )
    result = api.upload(
        debit(
            ("20260410", "架空商店", 1000, "200001", "確定済"),
            ("20260412", "架空書店", 800, "200002", "確定済"),
            # 日付が離れている
            ("20260420", "架空書店", 700, "200002", "確定済"),
        ),
        source_id=account["card"],
    )
    assert result["auto_linked_count"] == 1
    linked = [x for x in lines(api, nature="DETAIL") if x["transaction_id"]]
    assert [(x["amount"], x["is_auto_linked"]) for x in linked] == [(800, True)]


def test_same_approval_number_comes_first(api: Api, account: Any) -> None:
    others = [("20260410", card("架空商店", f"3{n:05}"), -1000) for n in range(210)]
    api.upload(
        bank(*others, ("20260420", card("架空書店", "200002"), -700)), source_id=account["bank"]
    )
    # 日付が離れているので、自動では結び付かない
    api.upload(debit(("20260410", "架空書店", 1000, "200002", "確定済")), source_id=account["card"])
    [line] = lines(api, nature="DETAIL")
    items = api.get(f"/source-lines/{line['id']}/link-candidates")["items"]
    assert len(items) == 211
    first = items[0]
    assert (first["has_same_approval_no"], first["days_apart"]) == (True, 10)
    assert first["amount_difference"] == -300
    assert not any(x["has_same_approval_no"] for x in items[1:])


def test_refused_link_is_not_made_again(api: Api, account: Any) -> None:
    used = ("架空商店", 1000, "200001", "確定済")
    api.upload(debit(("20260410", *used)), source_id=account["card"])
    text = card("架空商店", "200001")
    # 銀行の明細が後から届いても結び付ける
    result = api.upload(bank(("20260411", text, -1000)), source_id=account["bank"])
    assert result["auto_linked_count"] == 1
    [line] = lines(api, nature="DETAIL")
    api.post(f"/source-lines/{line['id']}/unlink")
    more = bank(("20260411", text, -1000), ("20260412", "普通預金", 1))
    assert api.upload(more, source_id=account["bank"])["auto_linked_count"] == 0
    transaction = api.get("/transactions")["items"][0]
    api.post(f"/source-lines/{line['id']}/link", {"transaction_id": transaction["id"]})
    [line] = lines(api, nature="DETAIL")
    assert (line["transaction_id"], line["is_auto_linked"]) == (transaction["id"], False)


# 未確定の利用


@pytest.mark.parametrize("is_pending_first", [True, False])
def test_pending_use_is_replaced_when_settled(
    api: Api, account: Any, is_pending_first: bool
) -> None:
    """確定で日付と額が変わっても、明細は 1 件になる。どちらを先に取り込んでもよい。"""
    api.upload(bank(("20260412", card("架空商店", "300001"), -1050)), source_id=account["bank"])
    files = [
        debit(("20260410", "架空商店", 1000, "300001", "未確定")),
        debit(("20260412", "架空商店", 1050, "300001", "確定済")),
    ]
    for content in files if is_pending_first else files[::-1]:
        api.upload(content, source_id=account["card"])
    assert lines(api, nature="DETAIL", link="unlinked") == []
    [linked] = lines(api, nature="DETAIL", link="linked")
    assert (linked["amount"], linked["is_pending"]) == (1050, False)


@pytest.mark.parametrize(
    ("day", "shop"), [("20260406", "架空商店"), ("20260412", "別の店"), ("20260610", "架空商店")]
)
@pytest.mark.parametrize("is_pending_first", [True, False])
def test_unrelated_use_does_not_replace_a_pending_one(
    api: Api, account: Any, day: str, shop: str, is_pending_first: bool
) -> None:
    """承認番号が同じでも、確定の前より早い日、遅すぎる日、店名の違う利用では置き換えない。"""
    files = [
        debit(("20260410", "架空商店", 1000, "300001", "未確定")),
        debit((day, shop, 5000, "300001", "確定済")),
    ]
    for content in files if is_pending_first else files[::-1]:
        api.upload(content, source_id=account["card"])
    assert sorted((x["amount"], x["is_pending"]) for x in lines(api, link="unlinked")) == [
        (1000, True),
        (5000, False),
    ]


def test_wrong_replacement_is_undone_when_the_use_is_settled(api: Api, account: Any) -> None:
    api.upload(bank(("20260410", card("架空商店", "300001"), -1000)), source_id=account["bank"])
    use = ("20260410", "架空商店", 1000, "300001")
    api.upload(debit((*use, "未確定")), source_id=account["card"])
    other = ("20260412", "架空商店", 5000, "300001", "確定済")
    api.upload(debit(other), source_id=account["card"])
    assert [x["amount"] for x in lines(api, nature="DETAIL", link="linked")] == [5000]
    api.upload(debit((*use, "確定済"), other), source_id=account["card"])
    [linked] = lines(api, nature="DETAIL", link="linked")
    assert (linked["amount"], linked["is_pending"]) == (1000, False)
    assert [x["amount"] for x in lines(api, nature="DETAIL", link="unlinked")] == [5000]


def test_same_use_becomes_settled(api: Api, account: Any) -> None:
    use = ("20260410", "架空商店", 1000, "300001")
    result = api.upload(debit((*use, "未確定")), source_id=account["card"])
    assert result["pending_count"] == 1
    assert lines(api)[0]["is_pending"]
    result = api.upload(debit((*use, "確定済")), source_id=account["card"])
    assert (result["new_count"], lines(api)[0]["is_pending"]) == (0, False)


def test_unknown_status_is_rejected(api: Api, account: Any) -> None:
    content = debit(("20260410", "架空商店", 1000, "300001", "不明"))
    problem = api.upload(content, 422, source_id=account["card"])
    assert "ステータス" in problem["errors"][0]["detail"]


# 返金


def test_refund_returns_the_expense(api: Api, account: Any) -> None:
    api.post(
        "/posting-rules",
        {"name": "店", "counterparty_pattern": "架空商店", "account_code": "sales",
         "auto_post": True, "direction": "IN"},
    )  # fmt: skip
    result = api.upload(
        bank(
            ("20260410", card("架空商店", "400001"), -1000),
            ("20260411", card("架空商店", "400002"), -600),
            ("20260412", card("架空商店", "400001", "取消"), 1000),
        ),
        source_id=account["bank"],
    )
    # 返金を、店名のルールで売上にしない
    assert result["auto_posted_count"] == 0
    paid, _, refund = api.get("/transactions")["items"]
    assert (paid["is_card_refund"], refund["is_card_refund"]) == (False, True)
    path = f"/transactions/{refund['id']}"
    waiting, *_ = api.get(f"{path}/suggestions")["suggestions"]
    assert (waiting["related_transaction_id"], waiting["lines"]) == (paid["id"], [])

    entry = {
        "entry_date": "2026-04-10",
        "lines": [
            {"side": "DEBIT", "account_code": "supplies", "amount": 1000,
             "invoice_status": "QUALIFIED"},
            {"side": "CREDIT", "account_code": "ordinary_deposit", "amount": 1000},
        ],
    }  # fmt: skip
    api.post(f"/transactions/{paid['id']}/posting", {"entry": entry})
    found, *_ = api.get(f"{path}/suggestions")["suggestions"]
    assert found["reason"] == "REFUND"
    returned = found["lines"][1]
    assert (returned["account_code"], returned["side"], returned["tax_category_code"]) == (
        "supplies", "CREDIT", "purchase_return_taxable_standard",
    )  # fmt: skip
    assert (returned["tax_date"], returned["invoice_status"]) == ("2026-04-10", "QUALIFIED")
    body = {
        "entry": {"entry_date": "2026-04-12", "lines": found["lines"]},
        "related_transaction_id": paid["id"],
    }
    posted = api.post(f"{path}/posting", body)["transaction"]
    assert (posted["related"]["id"], posted["related"]["amount"]) == (paid["id"], 1000)
    # 同じ支払いへの 2 回目の返金では、済んだ返金があることを示す
    api.upload(
        bank(("20260413", card("架空商店", "400001", "取消"), 1000), opening=99_400),
        source_id=account["bank"],
    )
    again = api.get("/transactions")["items"][-1]
    assert again["line_date"] == "2026-04-13"
    first, *_ = api.get(f"/transactions/{again['id']}/suggestions")["suggestions"]
    assert "ほかに 1 件の返金" in first["reason_detail"]


def test_refund_must_point_to_a_payment(api: Api, account: Any) -> None:
    api.upload(
        bank(("20260410", "普通預金", 5), ("20260412", card("架空商店", "400001", "取消"), 10)),
        source_id=account["bank"],
    )
    other, refund = api.get("/transactions")["items"]
    entry = {
        "entry_date": "2026-04-12",
        "lines": [
            {"side": "DEBIT", "account_code": "ordinary_deposit", "amount": 10},
            {"side": "CREDIT", "account_code": "supplies", "amount": 10},
        ],
    }
    body = {"entry": entry, "related_transaction_id": other["id"]}
    problem = api.post(f"/transactions/{refund['id']}/posting", body, 422)
    assert problem["code"] == "invalid_related_transaction"
