"""架空の 1 年分から作るデータ。金額は docs/design/screens の見本と同じ。"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import closing_contract as contract
import pytest
from closing_contract import model as m
from filing.etax.builder import read_fields
from filing.etax.procedures import Procedure
from filing.etax.schema import load_form
from filing.forms.definition import Rows, load
from filing.usecase import calculation, closings, etax

INPUTS = "/filing-years/2026/filing-inputs"
ADDRESS = "東京都千代田区架空町１丁目２番３号"
PAYEE = {"registration_no": None, "corporate_number": None}
CLIENT = {"name": "架空商事", "address": "東京都千代田区架空町４丁目５番６号", **PAYEE}
LANDLORD = {"name": "架空不動産", "address": "東京都千代田区架空町７丁目８番９号", **PAYEE}
MONTHLY = [225_000] * 6 + [575_000] * 6
EXPENSES = {
    "TAXES_AND_DUES": 18_000,
    "UTILITIES": 60_000,
    "TRAVEL": 184_000,
    "COMMUNICATION": 132_000,
    "ENTERTAINMENT": 48_000,
    "SUPPLIES": 96_000,
    "DEPRECIATION": 284_020,
    "OUTSOURCING": 400_000,
    "RENT": 288_000,
    "MISCELLANEOUS": 88_380,
}
EXTRA = {"新聞図書費": 39_600, "支払手数料": 12_000}
BALANCE = {
    "OTHER_DEPOSIT": (700_000, 229_500),
    "ACCOUNTS_RECEIVABLE": (110_000, 220_000),
    "TOOLS": (0, 144_975),
    "OWNER_DRAW": (0, 3_555_525),
    "ACCRUED_LIABILITIES": (10_000, 100_000),
    "OWNER_CONTRIBUTION": (0, 100_000),
    "CAPITAL": (800_000, 800_000),
}
ASSET = {
    "quantity": 1,
    "asset_class": "TOOLS",
    "revised_cost_amount": None,
    "guarantee_amount": None,
    "business_den": 100,
    "disposed_on": None,
    "is_converted": False,
}
ASSETS = [
    {
        **ASSET,
        "name": "作業机",
        "treatment": "STRAIGHT_LINE",
        "acquired_on": "2026-07-01",
        "service_started_on": "2026-07-01",
        "acquisition_amount": 150_000,
        "base_amount": 150_000,
        "useful_life_years": 15,
        "rate_num": 67,
        "rate_den": 1000,
        "months": 6,
        "depreciation_amount": 5_025,
        "business_num": 80,
        "expense_amount": 4_020,
        "closing_book_amount": 144_975,
    },
    {
        **ASSET,
        "name": "作業用ＰＣ",
        "treatment": "SMALL_ASSET_SPECIAL",
        "acquired_on": "2026-04-01",
        "service_started_on": "2026-04-01",
        "acquisition_amount": 280_000,
        "base_amount": 280_000,
        "useful_life_years": None,
        "rate_num": None,
        "rate_den": None,
        "months": 12,
        "depreciation_amount": 280_000,
        "business_num": 100,
        "expense_amount": 280_000,
        "closing_book_amount": 0,
    },
]


def content(return_type: str = "BLUE", outsourcing: int = 0) -> m.ClosingContent:
    """見本の決算。outsourcing を足すと、その分だけ所得が減る。"""
    expenses = {**EXPENSES, "OUTSOURCING": EXPENSES["OUTSOURCING"] + outsourcing}
    income = 4_800_000 - sum(expenses.values()) - sum(EXTRA.values())
    extra = [{"name": n, "amount": a} for n, a in EXTRA.items()]
    balance = {**BALANCE, "OWNER_DRAW": (0, 3_555_525 - outsourcing)}
    return m.ClosingContent.model_validate(
        {
            "contract_version": contract.VERSION,
            "year": 2026,
            "kind": "FINAL",
            "period": {
                "start": "2026-01-01",
                "end": "2026-12-31",
                "is_opened": False,
                "is_closed": False,
            },
            "settings": {
                "return_type": return_type,
                "other_taxable_sales": "NONE",
                "consumption_tax_method": "EXEMPT",
                "consumption_tax_special_code": None,
                "taxable_from": None,
                "tax_accounting": "INCLUDED",
                "invoice_registration_no": None,
                "invoice_registered_on": None,
            },
            "bookkeeping": {
                "is_double_entry": True,
                "first_posted_at": None,
                "last_posted_at": None,
            },
            "income_statement": {
                "rows": [
                    {"report_line": "SALES", "amount": 4_800_000, "accounts": []},
                    *(
                        {"report_line": line, "amount": amount, "accounts": []}
                        for line, amount in expenses.items()
                    ),
                    {
                        "report_line": "EXPENSE_EXTRA",
                        "amount": sum(EXTRA.values()),
                        "accounts": extra,
                    },
                ],
                "income_before_deductions_amount": income,
                "monthly": [
                    {"month": i, "sales_amount": amount, "purchases_amount": 0}
                    for i, amount in enumerate(MONTHLY, start=1)
                ],
                "reduced_rate_sales_amount": 0,
                "reduced_rate_purchases_amount": 0,
            },
            "balance_sheet": {
                "rows": [
                    {
                        "report_line": line,
                        "opening_amount": opening,
                        "closing_amount": closing,
                        "accounts": [],
                    }
                    for line, (opening, closing) in balance.items()
                ],
                "income_amount": income,
            },
            "breakdowns": {
                "sales_by_partner": [
                    {"partner": CLIENT, "amount": 1_320_000},
                    {"partner": None, "amount": 3_480_000},
                ],
                "purchases_by_partner": [],
                "depreciation": ASSETS,
                "wages": [],
                "rents": [
                    {
                        "partner": LANDLORD,
                        "property": "自宅兼事務所",
                        "key_money_amount": 0,
                        "rent_amount": 720_000,
                        "expense_amount": 288_000,
                    }
                ],
                "interests": [],
                "professional_fees": [],
                "bad_debt_allowance": None,
            },
            "withholdings": [
                {
                    "partner_ref": "a",
                    "partner": CLIENT,
                    "revenue_amount": 1_320_000,
                    "withheld_amount": 122_520,
                    "unreceived_amount": 0,
                }
            ],
            "asset_disposals": [],
            "consumption_tax": {
                "status": "EXEMPT",
                "reason": None,
                "liability_checked": False,
                "base_period_sales_amount": None,
                "interim_national_amount": None,
                "interim_local_amount": None,
                "method": None,
                "special_code": None,
                "annual_amount": None,
                "balance_amount": None,
                "result": None,
            },
            "tax_rules": [],
            "traces": [],
        }
    )


TAXPAYER = {
    "type": "TAXPAYER",
    "name": "架空　太郎",
    "name_kana": "カクウ　タロウ",
    "postal_code": "100-0000",
    "address": ADDRESS,
    "birth_date": "1990-01-01",
    "occupation": "ソフトウェア開発",
    "phone": "03-0000-0000",
    "tax_office": "麹町",
    "refund_account": {
        "bank_name": "架空銀行",
        "branch_name": "架空支店",
        "account_type": "ORDINARY",
        "account_number": "0000000",
    },
}
BUSINESS = {"trade_name": "架空開発"}
DEDUCTIONS = (
    {"kind": "SOCIAL_INSURANCE", "payee_name": "国民健康保険", "amount": 206_190},
    {"kind": "SOCIAL_INSURANCE", "payee_name": "国民年金", "amount": 213_810},
    {"kind": "LIFE_NEW", "payee_name": "架空生命", "amount": 96_000},
    {
        "kind": "DONATION",
        "payee_name": "架空町",
        "payee_address": "架空県架空郡架空町",
        "amount": 30_000,
        "donation_recipient": "HOMETOWN",
    },
)

type Make = Callable[..., etax.Made]


@pytest.fixture
def make(api: Any, procedure: Procedure, schemas: Path) -> Make:
    """決算と申告情報を入れて、データを作る。"""

    def run(
        closing: m.ClosingContent,
        *inputs: dict[str, Any],
        taxpayer: dict[str, Any] = TAXPAYER,
        business: dict[str, Any] = BUSINESS,
    ) -> etax.Made:
        raw = contract.encode(closing)
        fetched = closings.Fetched(
            kind="FINAL",
            snapshot_id="snapshot",
            revision=1,
            created_at="2027-01-10T00:00:00Z",
            content=raw,
            content_sha256=contract.digest(raw),
            contract_version=contract.VERSION,
            trial_notes=None,
        )
        with api.services.database.write() as connection:
            closings.save(api.services_context(connection), 2026, fetched)
        api.post(INPUTS, taxpayer)
        api.post(INPUTS, {"type": "BUSINESS", **business})
        for body in (*({"type": "DEDUCTION", **d} for d in DEDUCTIONS), *inputs):
            api.post(INPUTS, body)
        with api.services.database.read() as connection:
            calculated = calculation.run(api.services_context(connection), 2026)
        assert not calculated.result.problems
        return etax.make(etax.income_tax(calculated), procedure, schemas)

    return run


def fields(made: etax.Made) -> dict[tuple[str, str], list[str]]:
    assert made.problems == []
    assert made.document is not None
    return read_fields(made.document)


# e-Taxソフトに組み込んで確かめる、試験用のファイルと同じ値
STATEMENT = {
    "AMB00010": ADDRESS, "AMB00050": ADDRESS, "AMF00100": 4_800_000, "AMF00170": 4_800_000,
    "AMF00190": 18_000, "AMF00210": 60_000, "AMF00220": 184_000, "AMF00230": 132_000,
    "AMF00250": 48_000, "AMF00280": 96_000, "AMF00290": 284_020, "AMF00320": 400_000,
    "AMF00340": 288_000, "AMF00060": "新聞図書費 支払手数料", "AMF00360": "39600 12000",
    "AMF00370": 88_380, "AMF00380": 1_650_000, "AMF00390": 3_150_000, "AMF00440": 0,
    "AMF00490": 0, "AMF00500": 3_150_000, "AMF00510": 650_000, "AMF00530": 2_500_000,
    "AMF00600": 225_000, "AMF00780": 575_000, "AMF00930": 575_000, "AMF00980": 4_800_000,
    "AMF02140": LANDLORD["address"], "AMF02150": "架空不動産", "AMF02160": "自宅兼事務所",
    "AMF02200": 720_000, "AMF02210": 288_000, "AMF01520": 3_150_000, "AMF01540": 0,
    "AMF01550": 650_000, "AMF02240": "架空商事", "AMF02250": CLIENT["address"],
    "AMF02290": 1_320_000, "AMF02300": 3_480_000, "AMF02310": 4_800_000,
    "AMF01610": "作業机 作業用ＰＣ", "AMF01620": "1 1", "AMF01640": "150000 280000",
    "AMF01650": 150_000, "AMF01660": "定額法", "AMF01670": 15, "AMF01690": "0.067",
    "AMF01720": 6, "AMF01730": 5_025, "AMF01750": "5025 280000", "AMF01760": "80.00 100.00",
    "AMF01770": "4020 280000", "AMF01780": 144_975, "AMF01790": "措法28の2",
    "AMF01810": 5_025, "AMF01830": 285_025, "AMF01840": 284_020, "AMF01850": 144_975,
    "AMG00090": 700_000, "AMG00110": 110_000, "AMG00230": 810_000, "AMG00290": 229_500,
    "AMG00310": 220_000, "AMG00400": 144_975, "AMG00430": 3_555_525, "AMG00440": 4_150_000,
    "AMG00540": 10_000, "AMG00600": 800_000, "AMG00610": 810_000, "AMG00670": 100_000,
    "AMG00730": 100_000, "AMG00740": 800_000, "AMG00750": 3_150_000, "AMG00760": 4_150_000,
}  # fmt: skip
RETURN = {
    "ABB00025": 2, "ABB00030": 4_800_000, "ABB00300": 2_500_000, "ABB01130": 0,
    "ABB00410": 2_500_000, "ABB00450": 420_000, "ABB00470": 40_000, "ABB00550": 1_040_000,
    "ABB00555": 1_500_000, "ABB00490": 28_000, "ABB00560": 1_528_000, "ABB00580": 972_000,
    "ABB00590": 48_600, "ABB00670": 48_600, "ABB01010": 48_600, "ABB01020": 1_020,
    "ABB01030": 49_620, "ABB00710": 122_520, "ABB00720": -72_900, "ABB00760": 72_900,
    "ABB00800": 650_000, "ABD00020": "営業等", "ABD00030": CLIENT["address"],
    "ABD00040": "架空商事", "ABD00050": 1_320_000, "ABD00060": 122_520, "ABD00070": 122_520,
    "ABF00000": "措法28の2", "ABH00130": "国民健康保険 国民年金", "ABH00140": "206190 213810",
    "ABH00580": "206190 213810", "ABH00215": 96_000, "ABH00217": 96_000,
    "ABH00280": "架空県架空郡架空町", "ABH00290": "架空町", "ABH00300": 30_000,
    "ABI00240": 30_000,
}  # fmt: skip


def test_sample_year(make: Make) -> None:
    made = make(content())
    found = fields(made)
    for form, expected in (("KOA210", STATEMENT), ("KOA020", RETURN)):
        got = {tag: " ".join(found.get((form, tag), [])) for tag in expected}
        assert got == {tag: str(value) for tag, value in expected.items()}
    assert made.document is not None
    text = made.document.decode()
    # 参照の欄には、値を写さない
    assert '<ABA00140 IDREF="NOZEISHA_NM"/>' in text
    assert ">架空　太郎</NOZEISHA_NM>" in text
    assert "BANGO" not in text
    assert made.empty_fields == ["マイナンバー（本人）", "利用者識別番号", "提出年月日"]


def test_loss_year(make: Make) -> None:
    """赤字の年は、第四表に翌年に繰り越す額を書く。"""
    found = fields(make(content(outsourcing=4_000_000)))
    assert found["KOA020", "ABB00300"] == ["-850000"]
    assert found["KOA020", "ABP00020"] == ["-850000"]
    assert found["KOA210", "AMF00530"] == ["-850000"]


def test_white_return(make: Make) -> None:
    family = {
        "type": "FAMILY", "name": "架空　花子", "relation": "SPOUSE", "birth_date": "1991-01-01",
        "income_amount": 0, "is_family_employee": True, "worked_months": 12,
    }  # fmt: skip
    made = make(content("WHITE"), family)
    found = fields(made)
    assert not any(form == "KOA210" for form, _ in found)
    assert found["KOA110", "AIG00060"] == found["KOA020", "ABB00030"] == ["4800000"]
    assert found["KOA110", "AIG00380"] == ["860000"]
    assert found["KOA110", "AIG00400"] == found["KOA020", "ABB00300"] == ["2290000"]
    assert made.empty_fields[0] == "マイナンバー（本人、親族）"


def test_separate_taxation(api: Any, make: Make) -> None:
    api.put("/filing-years/2026/settings", {"income_kinds": ["LISTED_STOCK", "LISTED_DIVIDEND"]})
    income = {"type": "OTHER_INCOME", "payer_name": "架空証券"}
    stock = {**income, "kind": "LISTED_STOCK", "revenue_amount": 900_000, "expense_amount": 400_000}
    dividend = {**income, "kind": "LISTED_DIVIDEND", "revenue_amount": 100_000}
    found = fields(make(content(), stock, dividend))
    assert found["KOA020", "ABL00130"] == ["900000"]
    assert found["KOA020", "ABL00500"] == ["500000"]
    assert found["KOA020", "ABL00505"] == ["100000"]
    assert found["KOA020", "ABL00620"] == found["KOA020", "ABB00590"] == ["138600"]


def test_rows_continue_on_the_next_sheet(make: Make) -> None:
    deduction = {"type": "DEDUCTION", "kind": "SOCIAL_INSURANCE", "amount": 100}
    made = make(content(), *({**deduction, "payee_name": f"保険{i}"} for i in range(5)))
    names = fields(made)["KOA020", "ABH00130"]
    assert names == ["国民健康保険", "国民年金", *(f"保険{i}" for i in range(5))]
    assert made.document is not None
    text = made.document.decode()
    assert [text.count(f'<KOA020-2 page="{n}">') for n in (1, 2, 3, 4)] == [1, 1, 1, 0]
    # 計などの行でない欄は、1 枚目だけに書く
    assert text.count("<ABD00070>") == 1


def test_all_problems_are_shown_at_once(make: Make) -> None:
    wrong = {**TAXPAYER, "tax_office": "架空", "occupation": "開発㈱", "address": "架空町①"}
    made = make(content(), taxpayer=wrong)
    assert made.document is None
    assert {p.field: p.message for p in made.problems} == {
        "提出先の税務署": "税務署の名前を確かめてください（例：麹町）。一覧にありません",
        "住所": "e-Tax で使えない文字があります：「①」",
        "1 月 1 日の住所": "e-Tax で使えない文字があります：「①」",
        "1 ページ 損益計算書 住所": "e-Tax で使えない文字があります：「①」",
        "1 ページ 損益計算書 事業所所在地": "e-Tax で使えない文字があります：「①」",
        "職業": "e-Tax で使えない文字があります：「㈱」",
    }


def test_shared_field_with_another_value_is_noted(make: Make) -> None:
    """業種名の欄は、職業と同じ項目を指すので、別の値を書けない。"""
    made = make(content(), business={"trade_name": "架空開発", "business_type": "情報サービス"})
    assert made.notes == [
        "1 ページ 損益計算書 業種名には、職業と同じ「ソフトウェア開発」が入ります"
    ]


def test_too_long_text_names_the_field(make: Make, is_national: bool) -> None:
    if not is_national:
        pytest.skip("長さの上限は、国税庁のスキーマにだけある")
    made = make(content(), taxpayer={**TAXPAYER, "occupation": "あ" * 21})
    assert [(p.field, p.message) for p in made.problems] == [("職業", "20 文字までにしてください")]


def test_definitions_fit_the_schema(schemas: Path, procedure: Procedure) -> None:
    """欄の名前と、様式 1 枚の行の数が、スキーマと同じこと。"""
    for form in load():
        if form.form not in procedure.forms:
            continue
        tree = load_form(schemas, procedure.namespace, form.form, form.version)
        nodes = {node.tag: node for node in tree.walk()}
        assert form.tags() <= nodes.keys()
        for page in form.pages:
            for item in page.items:
                if isinstance(item, Rows):
                    assert (item.tag, nodes[item.tag].max_occurs) == (item.tag, item.max)


def test_loss_year_with_other_incomes(api: Any, make: Make) -> None:
    """譲渡の赤字、株式の赤字、雑損、特定親族のある年。"""
    kinds = ["TRANSFER", "OCCASIONAL", "LISTED_STOCK", "LISTED_DIVIDEND", "FUTURES"]
    api.put("/filing-years/2026/settings", {"income_kinds": kinds})
    income = {"type": "OTHER_INCOME", "payer_name": "架空"}
    transfer = {"kind": "TRANSFER", "term": "LONG", "expense_amount": 900_000}
    stock = {"kind": "LISTED_STOCK", "expense_amount": 500_000, "withheld_amount": 0}
    relative = {
        "type": "FAMILY", "name": "架空　次郎", "relation": "OTHER", "relation_name": "子",
        "birth_date": "2006-01-01", "income_amount": 900_000,
    }  # fmt: skip
    casualty = {
        "type": "DEDUCTION", "kind": "CASUALTY", "amount": 2_000_000, "casualty_cause": "台風",
        "casualty_on": "2026-09-01", "casualty_asset": "家財",
    }  # fmt: skip
    made = make(
        content(outsourcing=4_000_000),
        {**income, **transfer, "revenue_amount": 100_000},
        {**income, "kind": "OCCASIONAL", "revenue_amount": 600_000},
        {**income, **stock, "revenue_amount": 100_000},
        {**income, "kind": "LISTED_DIVIDEND", "revenue_amount": 100_000},
        {**income, "kind": "FUTURES", "revenue_amount": 100_000, "expense_amount": 300_000},
        relative,
        casualty,
    )
    found = {tag: texts for (form, tag), texts in fields(made).items() if form == "KOA020"}
    # 長期の赤字 800,000 を、特別控除の後の一時 100,000 と通算する
    assert found["ABN00330"] == ["-800000"]
    assert (found["ABN00360"], found["ABN00370"]) == (["-700000"], ["（△800,000）"])
    assert (found["ABN00400"], found["ABN00420"]) == (["500000"], ["（100,000）"])
    assert found["ABN01010"] == found["ABN01470"] == ["-700000"]
    assert found["ABN01520"] == found["ABP00020"] == ["-1550000"]
    # 株式の赤字は、配当と通算する前の額を書く
    assert (found["ABN00630"], found["ABP01530"]) == (["-400000"], ["300000"])
    assert found["ABP01540"] == ["200000"]
    assert found["ABY00253"] == ["61"]
    assert found["ABH00020"] == ["台風"]
    assert "ABB00410" not in found


def _account(**changes: Any) -> dict[str, Any]:
    return {**TAXPAYER, "refund_account": {"account_number": "0000000", **changes}}


def test_postal_account_uses_the_passbook_numbers(make: Make) -> None:
    postal = _account(bank_name="ゆうちょ銀行", postal_symbol="10000")
    made = make(content(), taxpayer=postal)
    assert made.problems == []
    assert made.document is not None
    text = made.document.decode()
    assert "<gen:kigobango1>10000</gen:kigobango1><gen:kigobango2>0000000</gen:kigobango2>" in text
    assert "kinyukikan_NM" not in text


def test_postal_account_needs_the_symbol(api: Any) -> None:
    postal = _account(bank_name="ゆうちょ銀行", branch_name="〇一八", account_type="ORDINARY")
    problem = api.post(INPUTS, postal, 422)
    assert problem["errors"][0]["pointer"] == "/refund_account/postal_symbol"
    bank = _account(bank_name="架空銀行", account_type="ORDINARY", postal_symbol="10000")
    api.post(INPUTS, bank, 400)
    api.post(INPUTS, _account(bank_name="架空銀行"), 400)


@pytest.mark.parametrize(
    ("bank", "branch", "expected"),
    [
        ("架空信用金庫", "本店", 'kinyukikan_KB="2">架空信用<'),
        ("架空銀行", "本店", 'shiten_KB="1">本店<'),
        ("架空農業協同組合", "架空支所", 'kinyukikan_KB="4">架空<'),
        ("架空銀行", "架空店", "<gen:shiten_NM>架空店<"),
    ],
)
def test_kind_of_the_bank_is_separated(make: Make, bank: str, branch: str, expected: str) -> None:
    account = _account(bank_name=bank, branch_name=branch, account_type="ORDINARY")
    made = make(content(), taxpayer=account)
    assert made.document is not None
    assert expected in made.document.decode()
    is_unknown = branch == "架空店"
    note = "還付金の受取口座の「架空店」の区分（銀行、支店など）"
    assert (note in made.empty_fields) == is_unknown
