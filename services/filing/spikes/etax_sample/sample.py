"""架空の人の、令和 8 年分の申告。金額は画面の見本と同じ。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from filing.etax import values as v
from filing.etax.builder import Form, Submission

SOFTWARE = "self-employed-kakuteishinkoku"
YEAR = 2026
ADDRESS = "東京都千代田区架空町１丁目２番３号"
CLIENT = "架空商事"
CLIENT_ADDRESS = "東京都千代田区架空町４丁目５番６号"
TAX_OFFICE = v.TaxOffice("01101", "麹町")

PERSON: dict[str, v.Scalar] = {
    "ZEIMUSHO": TAX_OFFICE,
    "TEISYUTSU_DAY": date(2027, 3, 1),
    "NOZEISHA_NM_KN": "カクウ　タロウ",
    "NOZEISHA_NM": "架空　太郎",
    "NOZEISHA_ZIP": v.ZipCode("100", "0000"),
    "NOZEISHA_ADR": ADDRESS,
    "NOZEISHA_YAGO_KN": "カクウカイハツ",
    "NOZEISHA_YAGO": "架空開発",
    "NOZEISHA_TEL": v.Phone("03", "0000", "0000"),
    "KANPU_KINYUKIKAN": v.BankAccount("架空", "1", "架空", "2", 1, "0000000"),
    "SHINKOKU_KBN": v.Code(1, "確定"),
}

SALES = 4_800_000
CLIENT_SALES = 1_320_000
WITHHELD = 10_210 * 12
MONTHLY_SALES = [225_000] * 6 + [575_000] * 6

EXPENSES = {
    "AMF00190": 18_000,  # 租税公課
    "AMF00210": 60_000,  # 水道光熱費
    "AMF00220": 184_000,  # 旅費交通費
    "AMF00230": 132_000,  # 通信費
    "AMF00250": 48_000,  # 接待交際費
    "AMF00280": 96_000,  # 消耗品費
    "AMF00290": 284_020,  # 減価償却費
    "AMF00320": 400_000,  # 外注工賃
    "AMF00340": 288_000,  # 地代家賃
    "AMF00370": 88_380,  # 雑費
}
ADDED_EXPENSES = {"新聞図書費": 39_600, "支払手数料": 12_000}
EXPENSE_TOTAL = sum(EXPENSES.values()) + sum(ADDED_EXPENSES.values())
PROFIT = SALES - EXPENSE_TOTAL
SPECIAL_DEDUCTION = 650_000
INCOME = PROFIT - SPECIAL_DEDUCTION


def _statement() -> v.Values:
    values: v.Values = {
        "AMB00010": ADDRESS,
        "AMB00050": ADDRESS,
        "AMF00030": v.MonthDay(1, 1),
        "AMF00040": v.MonthDay(12, 31),
        "AMF00100": SALES,
        "AMF00170": SALES,
        **EXPENSES,
        "AMF00355": [{"AMF00060": n, "AMF00360": a} for n, a in ADDED_EXPENSES.items()],
        "AMF00380": EXPENSE_TOTAL,
        "AMF00390": PROFIT,
        "AMF00440": 0,
        "AMF00490": 0,
        "AMF00500": PROFIT,
        "AMF00510": SPECIAL_DEDUCTION,
        "AMF00530": INCOME,
        # 2 ページ
        "AMF00980": sum(MONTHLY_SALES),
        "AMF02120": [
            {
                "AMF02140": "東京都千代田区架空町７丁目８番９号",
                "AMF02150": "架空不動産",
                "AMF02160": "自宅兼事務所",
                "AMF02200": 720_000,
                "AMF02210": 288_000,
            }
        ],
        "AMF01520": PROFIT,
        # ⑥（不動産所得）と比べた少ない方なので、不動産所得が無ければ 0
        "AMF01540": 0,
        "AMF01550": SPECIAL_DEDUCTION,
        # 3 ページ
        "AMF02230": [{"AMF02240": CLIENT, "AMF02250": CLIENT_ADDRESS, "AMF02290": CLIENT_SALES}],
        "AMF02300": SALES - CLIENT_SALES,
        "AMF02310": SALES,
        "AMF01600": [
            {
                "AMF01610": "作業机",
                "AMF01620": "1",
                "AMF01630": v.YearMonth(2026, 7),
                "AMF01640": 150_000,
                "AMF01650": 150_000,
                "AMF01660": "定額法",
                "AMF01670": 15,
                "AMF01690": Decimal("0.067"),
                "AMF01720": 6,
                "AMF01730": 5_025,
                "AMF01750": 5_025,
                "AMF01760": Decimal("80.00"),
                "AMF01770": 4_020,
                "AMF01780": 144_975,
            },
            {
                "AMF01610": "作業用ＰＣ",
                "AMF01620": "1",
                "AMF01630": v.YearMonth(2026, 4),
                "AMF01640": 280_000,
                "AMF01750": 280_000,
                "AMF01760": Decimal("100.00"),
                "AMF01770": 280_000,
                "AMF01790": "措法28の2",
            },
        ],
        "AMF01810": 5_025,
        "AMF01830": 285_025,
        "AMF01840": 284_020,
        "AMF01850": 144_975,
        # 4 ページ
        "AMG00010": date(2026, 12, 31),
        "AMG00050": v.MonthDay(1, 1),
        "AMG00090": 700_000,  # その他の預金
        "AMG00110": 110_000,  # 売掛金
        "AMG00230": 810_000,
        "AMG00250": v.MonthDay(12, 31),
        "AMG00290": 229_500,
        "AMG00310": 220_000,
        "AMG00400": 144_975,  # 工具器具備品
        "AMG00430": 3_555_525,  # 事業主貸
        "AMG00440": 4_150_000,
        "AMG00500": v.MonthDay(1, 1),
        "AMG00540": 10_000,  # 未払金
        "AMG00600": 800_000,  # 元入金
        "AMG00610": 810_000,
        "AMG00630": v.MonthDay(12, 31),
        "AMG00670": 100_000,
        "AMG00730": 100_000,  # 事業主借
        "AMG00740": 800_000,
        "AMG00750": PROFIT,
        "AMG00760": 4_150_000,
    }
    for month, amount in enumerate(MONTHLY_SALES):
        values[f"AMF{600 + 30 * month:05d}"] = amount
    return values


def _income_tax_return() -> v.Values:
    return {
        "ABA00110": v.TaxYear(YEAR + 1),
        "ABA00240": v.Code(1),
        "ABB00025": 2,
        "ABB00030": SALES,
        "ABB00300": INCOME,
        "ABB01130": 0,
        "ABB00410": INCOME,
        "ABB00450": 420_000,
        "ABB00470": 40_000,
        "ABB00550": 1_040_000,
        "ABB00555": 1_500_000,
        "ABB00490": 28_000,
        "ABB00560": 1_528_000,
        "ABB00580": 972_000,
        "ABB00590": 48_600,
        "ABB00670": 48_600,
        "ABB01010": 48_600,
        "ABB01020": 1_020,
        "ABB01030": 49_620,
        "ABB00710": WITHHELD,
        "ABB00720": -72_900,
        "ABB00760": 72_900,
        "ABB00800": SPECIAL_DEDUCTION,
        # 第二表
        "ABD00010": [
            {
                "ABD00020": "営業等",
                "ABD00025": "業務委託報酬",
                "ABD00030": CLIENT_ADDRESS,
                "ABD00040": CLIENT,
                "ABD00050": CLIENT_SALES,
                "ABD00060": WITHHELD,
            }
        ],
        "ABD00070": WITHHELD,
        "ABF00000": "措法28の2",
        "ABH00120": [
            {"ABH00130": "国民健康保険", "ABH00140": 206_190, "ABH00580": 206_190},
            {"ABH00130": "国民年金", "ABH00140": 213_810, "ABH00580": 213_810},
        ],
        "ABH00215": "96000",
        "ABH00217": "96000",
        "ABH00280": "架空県架空郡架空町",
        "ABH00290": "架空町",
        "ABH00300": 30_000,
        "ABI00240": 30_000,
    }


def income_tax(user_id: str, created_on: date) -> Submission:
    return Submission(
        namespace="shotoku",
        procedure_id="RKO0010",
        procedure_version="26.0.0",
        it={
            **PERSON,
            "NOZEISHA_ID": user_id,
            "ICHIGATSUIPPI_ADR": ADDRESS,
            "BIRTHDAY": date(1990, 1, 1),
            "SHOKUGYO": "ソフトウェア開発",
            "TETSUZUKI": v.Procedure("RKO0010", "所得税及び復興特別所得税申告"),
            "NENBUN": v.TaxYear(YEAR),
        },
        forms=(
            Form("KOA020", 24, _income_tax_return()),
            Form("KOA210", 12, _statement()),
        ),
        software=SOFTWARE,
        created_on=created_on,
    )


def consumption_tax(user_id: str, created_on: date) -> Submission:
    """一般用の申告書と付表 6。すべて標準税率の売上げで、2 割特例を使う。"""
    net_sales = SALES * 100 // 110
    base = net_sales // 1000 * 1000
    tax = base * 78 // 1000
    credit = tax * 80 // 100
    national = (tax - credit) // 100 * 100
    local = national * 22 // 78 // 100 * 100
    no = v.Code(2)
    name = {"NM": v.Ref("NOZEISHA_NM"), "KN": v.Ref("NOZEISHA_NM_KN")}
    trade = {"NM": v.Ref("NOZEISHA_YAGO"), "KN": v.Ref("NOZEISHA_YAGO_KN")}
    main: v.Values = {
        "AAI00060": trade["KN"],
        "AAI00070": trade["NM"],
        "AAI00100": name["KN"],
        "AAI00110": name["NM"],
        "AAJ00010": base,
        "AAJ00020": tax,
        "AAJ00050": credit,
        "AAJ00080": credit,
        "AAJ00090": 0,
        "AAJ00100": national,
        "AAJ00120": national,
        "AAJ00130": 0,
        "AAK00030": national,
        "AAK00060": local,
        "AAK00080": local,
        "AAK00090": 0,
        "AAK00130": national + local,
        "AAL00010": no,
        "AAL00020": no,
        "AAL00030": no,
        "AAL00040": no,
        "AAM00010": no,
        "AAM00020": v.Code(8),
        "AAM00030": 3_960,
        # 第二表
        "AAN00040": trade["KN"],
        "AAN00050": trade["NM"],
        "AAN00070": name["KN"],
        "AAN00080": name["NM"],
        "AAP00000": base,
        "AAQ00050": net_sales,
        "AAQ00060": net_sales,
        "AAR00030": 0,
        "AAS00000": tax,
        "AAT00050": tax,
        "AAU00000": 0,
        "AAW00010": national,
        "AAW00040": national,
    }
    schedule: v.Values = {
        "AYB00030": net_sales,
        "AYB00040": net_sales,
        "AYB00070": base,
        "AYB00080": base,
        "AYB00110": tax,
        "AYB00120": tax,
        "AYB00230": tax,
        "AYB00240": tax,
        "AYC00030": credit,
        "AYC00040": credit,
    }
    # 納付になるので、還付の口座は入れない
    person = {k: x for k, x in PERSON.items() if k != "KANPU_KINYUKIKAN"}
    return Submission(
        namespace="shohi",
        procedure_id="RSH0010",
        procedure_version="26.1.0",
        it={
            **person,
            "NOZEISHA_ID": user_id,
            "TETSUZUKI": v.Procedure("RSH0010", "消費税及び地方消費税申告(一般・個人)"),
            "KAZEI_KIKAN_FROM": date(YEAR, 1, 1),
            "KAZEI_KIKAN_TO": date(YEAR, 12, 31),
        },
        forms=(Form("SHA010", 10, main), Form("SHB070", 1, schedule)),
        software=SOFTWARE,
        created_on=created_on,
    )
