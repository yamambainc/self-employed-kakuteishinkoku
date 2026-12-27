"""国税庁の手引きの記載例と、画面の見本の 1 年分。

出典：
- 令和8年分 確定申告の手引き（記載例のある版）5・6・13 ページ
  https://www.nta.go.jp/taxes/shiraberu/shinkoku/tebiki/2026/pdf/001.pdf
- 令和8年分 確定申告の手引き（損失申告用）3 ページ
  https://www.nta.go.jp/taxes/shiraberu/shinkoku/tebiki/2026/pdf/003.pdf
"""

from collections.abc import Callable
from dataclasses import replace
from datetime import date

import pytest
from filing.domain.income_tax import (
    Casualty,
    Closing,
    CreditKind,
    Disability,
    ElectronicBooks,
    FamilyMember,
    IncomeKind,
    IncomeTaxResult,
    Medical,
    OtherIncome,
    Payments,
    PremiumKind,
    Relation,
    ReturnInput,
    ReturnType,
    Taxpayer,
)
from filing.domain.income_tax.context import Context
from filing.domain.income_tax.tax import settle
from taxrules import RuleBook

Run = Callable[[ReturnInput], IncomeTaxResult]


def guide_example() -> ReturnInput:
    """手引きの「国税太郎」。

    手引きは書面で提出するので、青色申告特別控除が 55 万円になる。このツールは e-Tax で申告する
    前提で 65 万円を引くので、不動産の経費を 10 万円減らして、所得を手引きと同じにする。
    """
    return ReturnInput(
        year=2026,
        closing=Closing(
            return_type=ReturnType.BLUE,
            revenue=40_572_600,
            income_before_deductions=5_367_200,
            family_salary=1_020_000,
        ),
        taxpayer=Taxpayer(birth_date=date(1959, 9, 1)),
        other_incomes=(
            OtherIncome(IncomeKind.REAL_ESTATE, 2_257_000, 467_800 - 100_000),
            OtherIncome(IncomeKind.DIVIDEND, 120_000, withheld=18_378, credit=CreditKind.STOCK),
            OtherIncome(IncomeKind.SALARY, 2_320_500),
            OtherIncome(IncomeKind.PUBLIC_PENSION, 780_100),
            OtherIncome(IncomeKind.OCCASIONAL, 2_500_000, 1_640_000),
        ),
        family=(
            FamilyMember(Relation.SPOUSE, date(1967, 6, 1)),
            FamilyMember(Relation.PARENT, date(1935, 3, 3), disability=Disability.SPECIAL),
            FamilyMember(Relation.OTHER, date(2004, 9, 1), income=1_160_000),
            FamilyMember(Relation.OTHER, date(2006, 11, 2)),
            FamilyMember(
                Relation.OTHER,
                date(2001, 5, 10),
                family_employee=True,
                worked_months=12,
                salary=1_020_000,
            ),
        ),
        payments=Payments(
            premiums={
                PremiumKind.SOCIAL_INSURANCE: 801_582 + 430_300,
                PremiumKind.MUTUAL_AID: 180_000,
                PremiumKind.LIFE_NEW: 204_000,
                PremiumKind.EARTHQUAKE: 25_000,
                PremiumKind.DONATION: 265_000,
            },
            medical=Medical(paid=211_400),
            casualty=Casualty(5_800_000, 4_800_000, 280_000),
        ),
        prepaid=240_000,
    )


def test_guide_example(run: Run, book: RuleBook) -> None:
    data = guide_example()
    result = run(data)
    incomes, netting = result.incomes, result.netting
    assert incomes.business == 5_367_200  # 1
    assert incomes.real_estate == 1_239_200  # 3
    assert incomes.dividend == 120_000  # 5
    assert incomes.salary == 1_544_000  # 6
    assert (incomes.public_pension, incomes.misc) == (0, 0)  # 7、10
    assert incomes.occasional == 360_000  # サ
    assert netting.transfer_and_occasional == 180_000  # 11
    assert netting.total == 8_450_400  # 12
    assert netting.total_income_except_pension == 8_450_400  # 56

    deductions = result.deductions
    assert deductions.social_insurance == 1_231_882  # 13
    assert deductions.mutual_aid == 180_000  # 14
    assert deductions.life_insurance == 60_000  # 15
    assert deductions.earthquake_insurance == 25_000  # 16
    assert deductions.student_and_disability == 750_000  # 19、20
    assert deductions.spouse == 380_000  # 21、22
    assert not deductions.special_spouse
    assert deductions.dependent == 1_210_000  # 23
    assert deductions.specific_relative == 60_000  # 24
    assert deductions.basic == 620_000  # 25
    assert deductions.subtotal == 4_516_882  # 26
    assert deductions.casualty == 230_000  # 27
    assert deductions.medical == 111_400  # 28
    assert deductions.donation == 263_000  # 29
    assert deductions.total == 5_121_282  # 30

    tax = result.tax
    assert tax.taxable == 3_329_000  # 31
    assert tax.calculated == 238_300  # 32
    assert tax.dividend_credit == 12_000  # 33

    # 手引きには、対応しない政党等寄附金等特別控除 14,000 円がある。引いた後の額から先を確かめる
    after = replace(tax, total=216_758)  # 46
    settlement = settle(Context(2026, book), data, after)
    assert settlement.withheld == 18_378  # 49
    assert settlement.declared == 198_300  # 50
    assert (settlement.payable, settlement.refundable) == (0, 41_700)  # 52、53
    assert not result.uses_loss_form
    assert not result.uses_separate_form


@pytest.mark.parametrize(
    ("extra", "misc", "except_pension"),
    [
        # 設例1：業務の雑所得
        ((OtherIncome(IncomeKind.MISC_BUSINESS, 150_000, 20_000, 15_315),), 130_000, 8_580_400),
        # 設例2：65 歳未満の年金と、暗号資産
        (
            (
                OtherIncome(IncomeKind.PUBLIC_PENSION, 580_100),
                OtherIncome(IncomeKind.MISC_OTHER, 150_000, 20_000),
            ),
            130_000,
            8_580_400,
        ),
    ],
)
def test_guide_misc_examples(
    run: Run, extra: tuple[OtherIncome, ...], misc: int, except_pension: int
) -> None:
    data = guide_example()
    others = tuple(i for i in data.other_incomes if i.kind is not IncomeKind.PUBLIC_PENSION)
    result = run(
        replace(
            data,
            taxpayer=Taxpayer(birth_date=date(1962, 1, 2)),
            other_incomes=others + extra,
        )
    )
    assert result.incomes.public_pension == 0
    assert result.incomes.misc == misc
    assert result.netting.total_income_except_pension == except_pension


def test_loss_guide_example(run: Run) -> None:
    """損失申告用の記載例のうち、対応する所得の部分。手引きは、残りを山林所得と通算している。"""
    result = run(
        ReturnInput(
            year=2026,
            closing=Closing(ReturnType.BLUE, 0, -1_440_000),
            taxpayer=Taxpayer(date(1980, 4, 1)),
            other_incomes=(
                OtherIncome(IncomeKind.TRANSFER_SHORT, 0, 60_000),
                OtherIncome(IncomeKind.TRANSFER_LONG, 1_000_000),
            ),
        )
    )
    assert result.incomes.transfer_short == 0  # 69
    assert result.incomes.transfer_long == 440_000  # 71
    assert result.netting.ordinary == -1_000_000  # 第1次通算後の経常所得
    assert result.netting.transfer_long == 0
    assert result.netting.net_loss == 1_000_000
    assert result.uses_loss_form


def mock_year(year: int = 2026) -> ReturnInput:
    """画面の見本（docs/design/screens）と同じ、架空の 1 年分。"""
    return ReturnInput(
        year=year,
        closing=Closing(
            return_type=ReturnType.BLUE,
            revenue=4_800_000,
            income_before_deductions=3_150_000,
            withheld=10_210 * 12,
        ),
        taxpayer=Taxpayer(birth_date=date(1990, 1, 1)),
        payments=Payments(
            premiums={
                PremiumKind.SOCIAL_INSURANCE: 420_000,
                PremiumKind.LIFE_NEW: 96_000,
                PremiumKind.DONATION: 30_000,
            }
        ),
    )


def test_mock_year(run: Run) -> None:
    result = run(mock_year())
    assert result.incomes.blue_special_deduction == 650_000
    assert result.incomes.business == 2_500_000
    assert result.deductions.life_insurance == 40_000
    assert result.deductions.donation == 28_000
    assert result.deductions.basic == 1_040_000
    assert result.deductions.total == 1_528_000
    assert result.tax.taxable == 972_000
    assert result.tax.calculated == 48_600
    assert result.tax.reconstruction == 1_020
    assert result.tax.total == 49_620
    assert result.settlement.declared == -72_900
    assert result.settlement.refundable == 72_900


def test_same_income_in_other_years(run: Run) -> None:
    # 令和7年分：基礎控除 88 万円。課税 1,132,000 → 56,600 + 1,188
    result = run(mock_year(2025))
    assert result.deductions.basic == 880_000
    assert (result.tax.calculated, result.tax.reconstruction) == (56_600, 1_188)
    assert result.settlement.refundable == 122_520 - 57_788

    # 令和9年分：復興 1.1% と防衛 1.0%。合計の税率は変わらない
    result = run(mock_year(2027))
    assert (result.tax.reconstruction, result.tax.defense) == (534, 486)
    assert result.settlement.refundable == 72_900

    # 令和9年分で優良な電子帳簿：控除 75 万円。課税 872,000 → 43,600 + 479 + 436
    result = run(replace(mock_year(2027), electronic_books=ElectronicBooks.SUPERIOR))
    assert result.incomes.blue_special_deduction == 750_000
    assert result.tax.total == 43_600 + 479 + 436
