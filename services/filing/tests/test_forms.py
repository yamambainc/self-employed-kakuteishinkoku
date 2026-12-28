"""様式の欄に入る値。"""

from dataclasses import replace
from datetime import date
from typing import Any

import pytest
from closing_contract import model as m
from filing.forms import income_tax
from filing.forms.definition import Rows, load
from filing.forms.render import cell_value, look_up, render
from filing.types.calculation import Calculated
from filing.usecase import calculation

INPUTS = "/filing-years/2026/filing-inputs"
PAYEE = m.Partner(
    name="架空商店", address="架空市", registration_no="T1234567890123", corporate_number=None
)


@pytest.fixture
def rich(filled: Any) -> Calculated:
    """どの明細にも行のある年分。金額の一致は求めない。"""
    kinds = ["SALARY", "TRANSFER", "OCCASIONAL", "LISTED_STOCK"]
    filled.put("/filing-years/2026/settings", {"income_kinds": kinds})
    spouse = {"type": "FAMILY", "name": "花子", "relation": "SPOUSE", "birth_date": "1991-01-01"}
    child = {"type": "FAMILY", "name": "次郎", "relation": "OTHER", "relation_name": "子"}
    worker = {"is_family_employee": True, "worked_months": 12, "salary_amount": 960_000}
    income = {"type": "OTHER_INCOME", "payer_name": "架空", "revenue_amount": 900_000}
    for body in (
        {**spouse, "income_amount": 0, "disability": "GENERAL"},
        {**child, "birth_date": "2015-04-01", "income_amount": 0, "lives_together": False,
         "address": "別の市"},
        {**child, "name": "一郎", "birth_date": "2000-04-01", "income_amount": 0, **worker},
        {**income, "kind": "SALARY", "withheld_amount": 5_000},
        {**income, "kind": "TRANSFER", "term": "SHORT"},
        {**income, "kind": "OCCASIONAL"},
        {**income, "kind": "LISTED_STOCK"},
        {"type": "DEDUCTION", "kind": "SOCIAL_INSURANCE", "payee_name": "国民年金", "amount": 9},
        {"type": "DEDUCTION", "kind": "DONATION", "payee_name": "架空町", "amount": 30_000,
         "donation_recipient": "HOMETOWN"},
        {"type": "DEDUCTION", "kind": "DONATION", "payee_name": "架空村", "amount": 10_000,
         "donation_recipient": "HOMETOWN"},
        {"type": "DEDUCTION", "kind": "DISABLED", "disability": "SPECIAL"},
    ):  # fmt: skip
        filled.post(INPUTS, body)
    with filled.services.database.read() as connection:
        found = calculation.run(filled.services_context(connection), 2026)
    return replace(found, content=_fill(found.content))


def _fill(content: m.ClosingContent) -> m.ClosingContent:
    wage = m.WageRow(
        name="架空", age=30, months=12, salary_amount=10, bonus_amount=1, withheld_amount=2
    )
    asset = m.DepreciationRow(
        name="作業机", quantity=1, asset_class="TOOLS", treatment="STRAIGHT_LINE",
        acquired_on=date(2026, 6, 20), service_started_on=date(2026, 7, 1),
        acquisition_amount=150_000, base_amount=150_000, useful_life_years=15,
        rate_num=67, rate_den=1000, revised_cost_amount=None, guarantee_amount=None, months=6,
        depreciation_amount=5_025, business_num=4, business_den=5, expense_amount=4_020,
        closing_book_amount=144_975, disposed_on=None, is_converted=False,
    )  # fmt: skip
    special = asset.model_copy(
        update={"treatment": "SMALL_ASSET_SPECIAL", "rate_num": None, "depreciation_amount": 7}
    )
    lump = asset.model_copy(update={"treatment": "LUMP_SUM_3Y"})
    amount = m.PartnerAmount(partner=PAYEE, amount=100)
    breakdowns = content.breakdowns.model_copy(
        update={
            "sales_by_partner": [
                m.PartnerAmount(partner=None, amount=2_999_600),
                *[amount] * 4,
            ],
            "purchases_by_partner": [amount],
            "depreciation": [asset, special, lump],
            "wages": [wage] * 6,
            "rents": [m.RentRow(partner=PAYEE, property="事務所", key_money_amount=1,
                                rent_amount=2, expense_amount=2)],
            "interests": [m.InterestRow(partner=PAYEE, closing_debt_amount=1, interest_amount=2,
                                        expense_amount=2)],
            "professional_fees": [m.ProfessionalFeeRow(partner=PAYEE, fee_amount=1,
                                                       expense_amount=1, withheld_amount=0)],
            "bad_debt_allowance": m.BadDebtAllowance(individual_amount=1, collective_base_amount=2,
                                                     collective_limit_amount=3, collective_amount=3),
        }
    )  # fmt: skip
    withheld = m.Withholding(
        partner_ref="x", partner=PAYEE, revenue_amount=5, withheld_amount=1, unreceived_amount=0
    )
    return content.model_copy(update={"breakdowns": breakdowns, "withholdings": [withheld]})


def test_every_field_has_a_value_to_look_up(rich: Calculated) -> None:
    """使わないページも含めて、定義が指す名前がすべてあること。"""
    built = income_tax.build(rich)
    empty = set()
    for form in load():
        if form.report == "consumption-tax-return":
            # 決算の欄の値をそのまま使う。test_consumption_tax_return.py で確かめる
            continue
        for page in form.pages:
            if page.when:
                look_up(built, page.when)
            for item in page.items:
                if not isinstance(item, Rows):
                    cell_value(item, built)
                    continue
                rows = look_up(built, item.rows)
                if not rows:
                    empty.add(item.rows)
                for row in rows:
                    for cell in item.fields:
                        cell_value(cell, row)
        render(form, built)
    # 追加した科目は、決算の締めのテストで作る
    assert empty == {
        "extra.EXPENSE_EXTRA",
        "balance.ASSET_EXTRA",
        "balance.liabilities_upper",
        "balance.liabilities_lower",
    }


def _lines(found: Calculated, report: str) -> dict[str, str]:
    form = next(f for f in load() if f.report == report)
    return {
        x.label: x.text for page in render(form, income_tax.build(found)).pages for x in page.lines
    }


def test_statement_details(rich: Calculated) -> None:
    lines = _lines(rich, "blue-return")
    # 上位 3 件のほかは「上記以外」に入れる
    assert lines["売上先 3 売上（収入）金額"] == "100"
    assert "売上先 4 売上（収入）金額" not in lines
    assert lines["上記以外の売上先の計（雑収入を含む）"] == "2,999,700"
    assert lines["売上先 1 登録番号"] == "1234567890123"
    # 様式の 4 行に入らない人は「その他」にまとめる
    assert (lines["給料賃金 その他の人数"], lines["給料賃金 その他の合計"]) == ("2", "22")
    assert lines["給料賃金 合計の計"] == "66"
    assert lines["減価償却 1 ㋩ 償却率又は改定償却率"] == "0.067"
    assert lines["減価償却 1 ㋠ 事業専用割合（%）"] == "80"
    assert lines["減価償却 2 摘要"] == "措法28の2"
    assert lines["減価償却 2 ㋭ 本年分の普通償却費"] == ""
    assert lines["減価償却 3 ㋩ 償却率又は改定償却率"] == "1/3"
    assert lines["専従者給与 1 年齢"] == "26"
    # 不動産所得が無ければ、特別控除は事業所得からだけ引く
    assert lines["特別控除 ⑧ 65 万円などと⑥の少ない方"] == "0"
    assert lines["特別控除 ⑨ 青色申告特別控除額"] == "650,000"
    assert lines["特別控除（10 万円の場合）⑨ 青色申告特別控除額"] == ""


def test_return_details(rich: Calculated) -> None:
    lines = _lines(rich, "income-tax-return")
    assert lines["分離"] == "1"
    assert lines["㉛ 課税される所得金額"] == ""
    assert lines["㋡ 収入 上場株式等の譲渡"] == "900,000"
    assert lines["所得の内訳 1 所得の種類"] == "営業等"
    assert lines["所得の内訳 2 所得の種類"] == "給与"
    assert (lines["寄附先の名称"], lines["寄附金"]) == ("架空町 ほか", "40,000")
    assert lines["親族 1 16 歳未満"] == "1"
    assert (lines["別居の者の氏名"], lines["別居の者の住所"]) == ("次郎", "別の市")
    assert (lines["事業専従者 1 氏名"], lines["事業専従者 1 専従者給与（控除）額"]) == (
        "一郎",
        "960,000",
    )
    assert (lines["本人 障害者"], lines["本人 特別障害者"]) == ("", "1")
    assert lines["配偶者 障害者"] == "1"


def _transcribed(api: Any) -> list[dict[str, str]]:
    pages = api.get("/filing-years/2026/transcription/income-tax-return")["pages"]
    return [{x["label"]: x["text"] for x in page["lines"]} for page in pages]


LOSS = {"origin_year": 2025, "kind": "NET_LOSS", "origin_return_type": "BLUE"}


def _carry(api: Any, amount: int) -> None:
    api.post("/loss-carryovers", {**LOSS, "amount": amount})
    answer = {"code": "UNSUPPORTED_LOSS", "answer": "NONE"}
    api.post("/filing-years/2026/confirmations", answer)


def test_total_income_is_after_the_used_loss(filled: Any) -> None:
    _carry(filled, 300_000)
    first = _transcribed(filled)[0]
    assert first["⑫ 所得 合計"] == "1,950,000"
    assert first["62 本年分で差し引く繰越損失額"] == "300,000"
    assert first["㉛ 課税される所得金額"] == "910,000"


def test_loss_form_leaves_the_first_page_blank(filled: Any) -> None:
    _carry(filled, 9_000_000)
    first, *_, third, fourth = _transcribed(filled)
    for name in ("⑫ 所得 合計", "⑪ 所得 総合譲渡・一時", "㉛ 課税される所得金額"):
        assert first[name] == ""
    assert first["㉜ 上の㉛に対する税額 又は第三表の 94"] == "0"
    assert third["81 損失額又は所得金額の合計額"] == "2,250,000"
    assert fourth["前年 青色 翌年分以後に繰り越す損失額"] == "6,750,000"


def test_business_loss_is_written_as_negative(filled: Any, books: Any) -> None:
    books.post("/fiscal-years/2026/reopen", {"reason": "x"})
    books.entry("supplies", "ordinary_deposit", 3_750_000, "2026-06-01")
    filled.import_closing("TRIAL")
    answer = {"code": "UNSUPPORTED_LOSS", "answer": "NONE"}
    filled.post("/filing-years/2026/confirmations", answer)
    *_, third, fourth = _transcribed(filled)
    assert third["81 損失額又は所得金額の合計額"] == "△ 850,000"
    assert fourth["82 青色申告者の損失の金額"] == "△ 850,000"


def test_short_term_gain_is_not_counted_twice(filled: Any) -> None:
    _carry(filled, 9_000_000)
    kinds = {"income_kinds": ["TRANSFER", "OCCASIONAL"]}
    filled.put("/filing-years/2026/settings", kinds)
    income = {"type": "OTHER_INCOME", "payer_name": "架空"}
    short = {"kind": "TRANSFER", "term": "SHORT", "revenue_amount": 800_000}
    filled.post(INPUTS, {**income, **short})
    filled.post(INPUTS, {**income, "kind": "OCCASIONAL", "revenue_amount": 700_000})
    third = _transcribed(filled)[2]
    # 特別控除の 50 万円ずつを引いた後の額
    assert third["損失額又は所得金額 総合譲渡（短期）"] == "300,000"
    assert third["損失額又は所得金額 総合譲渡・一時"] == "100,000"
    assert third["81 損失額又は所得金額の合計額"] == "2,650,000"


def test_only_relevant_family_is_listed(filled: Any) -> None:
    far = {"lives_together": False, "address": "別の市"}
    child = {"type": "FAMILY", "relation": "OTHER", "relation_name": "子"}
    for body in (
        {"type": "FAMILY", "name": "花子", "relation": "SPOUSE", "birth_date": "1991-01-01",
         "income_amount": 5_000_000, **far},
        {**child, "name": "一郎", "birth_date": "1996-01-01", "income_amount": 5_000_000, **far},
        # 特定親族
        {**child, "name": "次郎", "birth_date": "2006-01-01", "income_amount": 900_000, **far},
        {**child, "name": "三郎", "birth_date": "2015-01-01", "income_amount": 0},
    ):  # fmt: skip
        filled.post(INPUTS, body)
    answer = {"code": "UNSUPPORTED_DEDUCTION", "answer": "NONE"}
    filled.post("/filing-years/2026/confirmations", answer)
    second = _transcribed(filled)[1]
    assert second["配偶者 氏名"] == ""
    assert (second["親族 1 氏名"], second["親族 2 氏名"]) == ("次郎", "三郎")
    # 特定親族特別控除の額を、万円の単位で書く
    assert (second["親族 1 特親"], second["親族 2 特親"]) == ("61", "")
    assert "親族 3 氏名" not in second
    assert second["別居の者の氏名"] == "次郎"


def test_year_end_adjusted_premiums_are_separated(filled: Any) -> None:
    life = {"type": "DEDUCTION", "kind": "LIFE_NEW", "payee_name": "架空生命", "amount": 90_000}
    filled.post(INPUTS, {**life, "year_end_adjusted_amount": 90_001}, 400)
    filled.post(INPUTS, {**life, "year_end_adjusted_amount": 50_000})
    second = _transcribed(filled)[1]
    assert second["新生命保険料"] == "90,000"
    assert second["新生命保険料のうち年末調整等以外"] == "40,000"


def test_white_return(api: Any, books: Any) -> None:
    books.put("/fiscal-years/2026/settings",
              {"return_type": "WHITE", "consumption_tax_method": "EXEMPT"})  # fmt: skip
    api.import_closing("TRIAL")
    for body in (
        {"type": "TAXPAYER", "name": "架空 太郎", "name_kana": "カクウ タロウ",
         "postal_code": "100-0000", "address": "架空市", "birth_date": "1990-01-01",
         "tax_office": "麹町"},
        {"type": "FAMILY", "name": "花子", "relation": "SPOUSE", "birth_date": "1991-01-01",
         "income_amount": 0, "is_family_employee": True, "worked_months": 12},
    ):  # fmt: skip
        api.post(INPUTS, body)
    for code in ("UNSUPPORTED_INCOME", "UNSUPPORTED_TAX_CREDIT", "UNSUPPORTED_DEDUCTION"):
        api.post("/filing-years/2026/confirmations", {"code": code, "answer": "NONE"})
    lines = {
        x["code"] or x["label"]: x["text"]
        for page in api.get("/filing-years/2026/transcription/income-expense-statement")["pages"]
        for x in page["lines"]
    }
    assert (lines["G37"], lines["G38"], lines["G39"]) == ("2,900,000", "860,000", "2,040,000")
    second = api.get("/filing-years/2026/transcription/income-tax-return")["pages"][1]["lines"]
    amounts = {x["label"]: x["text"] for x in second}
    assert amounts["事業専従者 1 専従者給与（控除）額"] == "860,000"


def test_offsetting_steps_of_the_loss_form(filled: Any, books: Any) -> None:
    """国税庁の手引き（損失申告用）の記載例のうち、山林のほかの部分。"""
    books.post("/fiscal-years/2026/reopen", {"reason": "x"})
    books.entry("supplies", "ordinary_deposit", 4_340_000, "2026-06-01")
    filled.import_closing("TRIAL")
    answer = {"code": "UNSUPPORTED_LOSS", "answer": "NONE"}
    filled.put("/filing-years/2026/settings", {"income_kinds": ["TRANSFER"]})
    transfer = {"type": "OTHER_INCOME", "kind": "TRANSFER"}
    filled.post(
        INPUTS, {**transfer, "term": "SHORT", "revenue_amount": 0, "expense_amount": 60_000}
    )
    filled.post(INPUTS, {**transfer, "term": "LONG", "revenue_amount": 1_000_000})
    filled.post("/filing-years/2026/confirmations", answer)
    third = _transcribed(filled)[2]
    expected = {
        "67 経常所得": "△ 1,440,000",
        "差引金額 総合譲渡（短期）": "",
        "差引金額 総合譲渡（短期） 通算前": "（△60,000）",
        "差引金額 総合譲渡（長期）": "940,000",
        "差引金額 総合譲渡（長期） 通算前": "（1,000,000）",
        "特別控除額 総合譲渡（長期）": "500,000",
        "71 総合譲渡（長期）": "440,000",
        "71 総合譲渡（長期） 通算前": "",
        "通算前 総合譲渡（長期）": "440,000",
        "第 1 次通算後 経常所得": "△ 1,000,000",
        "第 1 次通算後 総合譲渡（長期）": "",
        "81 損失額又は所得金額の合計額": "△ 1,000,000",
    }
    assert {name: third[name] for name in expected} == expected


def test_casualty_details_are_written(filled: Any) -> None:
    loss = {"type": "DEDUCTION", "kind": "CASUALTY", "amount": 900_000}
    detail = {"casualty_cause": "台風", "casualty_on": "2026-09-01", "casualty_asset": "家財"}
    filled.post(INPUTS, {**loss, **detail})
    second = _transcribed(filled)[1]
    assert second["雑損控除 損害の原因"] == "台風"
    assert second["雑損控除 損害年月日"] == "2026年9月1日"
    other = {"type": "DEDUCTION", "kind": "LIFE_NEW", "payee_name": "架空生命", "amount": 1}
    assert filled.post(INPUTS, {**other, **detail}, 400)["code"] == "invalid_request"
