"""段階ごとの境界と、決まりの組み合わせ。期待値の根拠は docs/tax の各ページ。"""

from collections.abc import Callable
from dataclasses import replace
from datetime import date

import pytest
from filing.domain.income_tax import (
    BlueCondition,
    Casualty,
    Closing,
    CreditKind,
    Declared,
    Disability,
    ElectronicBooks,
    FamilyMember,
    IncomeKind,
    IncomeTaxResult,
    InputError,
    LossCarryover,
    LossKind,
    Medical,
    OtherIncome,
    Payments,
    PremiumKind,
    Relation,
    ReturnInput,
    ReturnType,
    Taxpayer,
    UnsupportedError,
    blue_deduction_options,
    calculate,
    canonical_json,
)
from taxrules import RuleBook

Run = Callable[[ReturnInput], IncomeTaxResult]
BLUE, WHITE = ReturnType.BLUE, ReturnType.WHITE


def make(
    before: int,
    *others: OtherIncome,
    year: int = 2026,
    return_type: ReturnType = WHITE,
    **changes: object,
) -> ReturnInput:
    """白色なら、控除前の所得がそのまま事業所得になる。"""
    data = ReturnInput(
        year=year,
        closing=Closing(return_type, max(0, before), before),
        taxpayer=Taxpayer(date(1980, 4, 1)),
        other_incomes=others,
    )
    return replace(data, **changes)  # type: ignore[arg-type]


# 青色申告特別控除


@pytest.mark.parametrize(
    ("year", "books", "double_entry", "expected"),
    [
        (2026, ElectronicBooks.NONE, True, 650_000),
        (2026, ElectronicBooks.SUPERIOR, True, 650_000),
        (2026, ElectronicBooks.NONE, False, 100_000),
        (2027, ElectronicBooks.NONE, True, 650_000),
        (2027, ElectronicBooks.SUPERIOR, True, 750_000),
        (2027, ElectronicBooks.SEAMLESS, True, 750_000),
        (2027, ElectronicBooks.SUPERIOR, False, 100_000),
    ],
)
def test_blue_deduction_limit(
    run: Run, year: int, books: ElectronicBooks, double_entry: bool, expected: int
) -> None:
    data = make(3_000_000, year=year, return_type=BLUE)
    data = replace(
        data,
        closing=replace(data.closing, double_entry=double_entry),
        electronic_books=books,
        revenue_two_years_ago=1,
    )
    assert run(data).incomes.blue_special_deduction == expected


@pytest.mark.parametrize("double_entry", [True, False])
def test_blue_deduction_shows_its_premise(run: Run, double_entry: bool) -> None:
    data = make(3_000_000, return_type=BLUE)
    data = replace(data, closing=replace(data.closing, double_entry=double_entry))
    premises = [s for s in run(data).steps if "期限内に e-Tax で申告する前提" in s.formula]
    assert len(premises) == double_entry


@pytest.mark.parametrize(("revenue", "expected"), [(10_000_000, 100_000), (10_000_001, 0)])
def test_simple_bookkeeping_limit_from_2027(run: Run, revenue: int, expected: int) -> None:
    data = make(3_000_000, year=2027, return_type=BLUE, revenue_two_years_ago=revenue)
    data = replace(data, closing=replace(data.closing, double_entry=False))
    assert run(data).incomes.blue_special_deduction == expected
    with pytest.raises(InputError, match="前々年"):
        run(replace(data, revenue_two_years_ago=None))


@pytest.mark.parametrize(
    ("business", "real_estate", "deduction", "after"),
    [
        (3_000_000, 200_000, 650_000, (2_550_000, 0)),
        (3_000_000, 900_000, 650_000, (3_000_000, 250_000)),
        (300_000, 200_000, 500_000, (0, 0)),
        (649_999, 0, 649_999, (0, 0)),
        (650_001, 0, 650_000, (1, 0)),
        # 限度額は、損益通算の前の黒字だけで求める
        (3_000_000, -500_000, 650_000, (2_350_000, -500_000)),
        (-500_000, 900_000, 650_000, (-500_000, 250_000)),
        (-500_000, 0, 0, (-500_000, 0)),
    ],
)
def test_blue_deduction_takes_real_estate_first(
    run: Run, business: int, real_estate: int, deduction: int, after: tuple[int, int]
) -> None:
    other = OtherIncome(IncomeKind.REAL_ESTATE, max(0, real_estate), max(0, -real_estate))
    incomes = run(make(business, other, return_type=BLUE)).incomes
    assert incomes.blue_special_deduction == deduction
    assert (incomes.business, incomes.real_estate) == after


# 白色の事業専従者控除


def employee(relation: Relation, months: int = 12) -> FamilyMember:
    return FamilyMember(relation, date(1985, 1, 1), family_employee=True, worked_months=months)


@pytest.mark.parametrize(
    ("before", "relations", "expected"),
    [
        (3_000_000, (Relation.SPOUSE,), 860_000),
        (3_000_000, (Relation.OTHER,), 500_000),
        (3_000_000, (Relation.SPOUSE, Relation.OTHER), 1_360_000),
        (1_719_999, (Relation.SPOUSE,), 859_999),
        (1_720_000, (Relation.SPOUSE,), 860_000),
        (1_000_000, (Relation.SPOUSE, Relation.OTHER), 333_333 * 2),
        (-1, (Relation.SPOUSE,), 0),
    ],
)
def test_white_family_deduction(
    run: Run, before: int, relations: tuple[Relation, ...], expected: int
) -> None:
    result = run(make(before, family=tuple(map(employee, relations))))
    assert result.incomes.white_family_deduction == expected
    assert result.incomes.business == before - expected
    assert result.deductions.spouse == 0
    assert result.deductions.dependent == 0


def test_family_employee_conditions(run: Run) -> None:
    with pytest.raises(InputError, match="要件"):
        run(make(3_000_000, family=(employee(Relation.SPOUSE, months=6),)))
    assert run(make(3_000_000, family=(employee(Relation.SPOUSE, months=7),)))


# 給与と年金


@pytest.mark.parametrize(
    ("salary", "disability", "expected"),
    [
        (8_500_000, Disability.SPECIAL, 6_550_000),
        (8_500_001, Disability.SPECIAL, 6_550_000),  # 1 円の 10% を切り上げる
        (10_000_000, Disability.SPECIAL, 8_050_000 - 150_000),
        (12_000_000, Disability.SPECIAL, 10_050_000 - 150_000),
        (12_000_000, Disability.GENERAL, 10_050_000),
    ],
)
def test_salary_adjustment(run: Run, salary: int, disability: Disability, expected: int) -> None:
    data = make(0, OtherIncome(IncomeKind.SALARY, salary))
    data = replace(data, taxpayer=replace(data.taxpayer, disability=disability))
    assert run(data).incomes.salary == expected


@pytest.mark.parametrize(("birth", "expected"), [(date(2004, 1, 2), 1), (date(2004, 1, 1), 0)])
def test_salary_adjustment_for_young_dependent(run: Run, birth: date, expected: int) -> None:
    """2004-01-01 生まれは、2026-12-31 に 23 歳になる。"""
    child = FamilyMember(Relation.OTHER, birth)
    data = make(0, OtherIncome(IncomeKind.SALARY, 10_000_000), family=(child,))
    assert run(data).incomes.salary == 8_050_000 - 150_000 * expected


def test_salary_and_pension_adjustment(run: Run) -> None:
    data = make(
        0,
        OtherIncome(IncomeKind.SALARY, 1_000_000),
        OtherIncome(IncomeKind.PUBLIC_PENSION, 1_150_000),
    )
    data = replace(data, taxpayer=Taxpayer(date(1950, 1, 1)))
    # 給与 26 万円（上限 10 万円）＋ 年金 5 万円 − 10 万円 = 5 万円
    incomes = run(data).incomes
    assert (incomes.salary, incomes.public_pension) == (260_000 - 50_000, 50_000)


@pytest.mark.parametrize(
    ("birth", "other", "expected"),
    [
        (date(1962, 1, 1), 0, 900_000),  # 2026-12-31 に 65 歳
        (date(1962, 1, 2), 0, 1_225_000),
        (date(1962, 1, 1), 10_000_000, 900_000),
        (date(1962, 1, 1), 10_000_001, 1_000_000),
        (date(1962, 1, 1), 20_000_001, 1_100_000),
    ],
)
def test_pension(run: Run, birth: date, other: int, expected: int) -> None:
    data = make(other, OtherIncome(IncomeKind.PUBLIC_PENSION, 2_000_000))
    assert run(replace(data, taxpayer=Taxpayer(birth))).incomes.public_pension == expected


def test_misc_incomes_offset_each_other_but_not_others(run: Run) -> None:
    data = make(
        1_000_000,
        OtherIncome(IncomeKind.MISC_BUSINESS, 100_000, 400_000),
        OtherIncome(IncomeKind.MISC_OTHER, 200_000),
    )
    result = run(data)
    assert result.incomes.misc == 0
    assert result.netting.total == 1_000_000


# 損益通算


def test_loss_is_taken_from_transfers_in_order(run: Run) -> None:
    others = (
        OtherIncome(IncomeKind.TRANSFER_SHORT, 700_000),
        OtherIncome(IncomeKind.TRANSFER_LONG, 1_000_000),
        OtherIncome(IncomeKind.OCCASIONAL, 900_000),
    )
    netting = run(make(-500_000, *others)).netting
    # 特別控除 50 万円の後の短期 20 万円、長期 100 万円、一時 40 万円から、50 万円を引く
    assert (netting.transfer_short, netting.transfer_long, netting.occasional) == (
        0,
        700_000,
        400_000,
    )
    assert netting.total == 550_000


def test_transfer_loss_reduces_occasional_then_ordinary(run: Run) -> None:
    others = (
        OtherIncome(IncomeKind.TRANSFER_SHORT, 0, 700_000),
        OtherIncome(IncomeKind.OCCASIONAL, 900_000),
    )
    netting = run(make(1_000_000, *others)).netting
    assert (netting.occasional, netting.ordinary, netting.total) == (0, 700_000, 700_000)


def test_land_loan_interest_is_excluded_from_loss(run: Run) -> None:
    def total(interest: int) -> int:
        loss = OtherIncome(IncomeKind.REAL_ESTATE, 0, 500_000, land_loan_interest=interest)
        return run(make(1_000_000, loss)).netting.total

    assert (total(0), total(200_000), total(600_000)) == (500_000, 700_000, 1_000_000)


def test_half_taxation_is_rounded_down(run: Run) -> None:
    result = run(make(0, OtherIncome(IncomeKind.OCCASIONAL, 500_003)))
    assert result.netting.total == 1


def test_business_loss_does_not_offset_stock(run: Run) -> None:
    result = run(make(-1_000_000, OtherIncome(IncomeKind.LISTED_STOCK, 3_000_000)))
    assert result.netting.total == 0
    assert result.netting.total_income == 3_000_000
    assert result.netting.net_loss == 1_000_000
    # 白色申告の純損失は繰り越せないが、第四表は使う
    assert result.new_losses == ()
    assert result.uses_loss_form
    assert not result.uses_separate_form


# 分離課税


def test_listed_stock_loss_offsets_dividend_and_carries_rest(run: Run) -> None:
    result = run(
        make(
            5_000_000,
            OtherIncome(IncomeKind.LISTED_STOCK, 0, 1_000_000),
            OtherIncome(IncomeKind.LISTED_DIVIDEND, 300_000),
            OtherIncome(IncomeKind.GENERAL_STOCK, 400_000),
        )
    )
    assert result.incomes.listed_dividend == 0
    assert result.incomes.general_stock == 400_000
    assert result.new_losses == (LossCarryover(2026, LossKind.LISTED_STOCK, WHITE, 700_000),)
    assert result.uses_separate_form


def test_loss_outside_broker_is_not_carried(run: Run) -> None:
    result = run(
        make(
            0,
            OtherIncome(IncomeKind.LISTED_STOCK, 0, 1_000_000, through_broker=False),
            OtherIncome(IncomeKind.LISTED_STOCK, 0, 200_000),
        )
    )
    assert [loss.amount for loss in result.new_losses] == [200_000]


def test_separate_tax_after_deductions(run: Run) -> None:
    """所得控除は総合課税から引き、残りを分離課税から引く。千円未満は種類ごとに切り捨てる。"""
    result = run(
        make(
            500_000,
            OtherIncome(IncomeKind.GENERAL_STOCK, 1_000_999),
            OtherIncome(IncomeKind.LISTED_STOCK, 1_000_999),
            OtherIncome(IncomeKind.FUTURES, 1_000_999),
        )
    )
    assert result.deductions.total == 1_040_000
    taxable = result.tax.taxable_separate
    assert result.tax.taxable == 0
    assert (taxable.general_stock, taxable.listed_stock, taxable.futures) == (
        460_000,
        1_000_000,
        1_000_000,
    )
    assert result.tax.calculated == 69_000 + 150_000 + 150_000


# 繰越損失


def test_carryovers_oldest_first_and_net_loss_before_casualty(run: Run) -> None:
    losses = (
        LossCarryover(2025, LossKind.NET_LOSS, BLUE, 500_000),
        LossCarryover(2024, LossKind.CASUALTY_LOSS, BLUE, 300_000),
        LossCarryover(2024, LossKind.NET_LOSS, BLUE, 400_000),
        LossCarryover(2023, LossKind.CASUALTY_LOSS, BLUE, 200_000),
    )
    result = run(make(1_000_000, carryovers=losses))
    uses = result.after_carryover.uses
    assert [use.source for use in uses] == list(losses)
    assert [use.used for use in uses] == [100_000, 300_000, 400_000, 200_000]
    assert [use.remaining for use in uses] == [400_000, 0, 0, 0]
    assert result.uses_loss_form
    # 合計所得金額は、繰越控除の前の額
    assert result.netting.total_income == 1_000_000


@pytest.mark.parametrize(
    ("origin", "used", "remaining", "expired"),
    [(2022, 0, 0, True), (2021, 0, 0, True), (2023, 100, 0, False), (2024, 100, 900, False)],
)
def test_carryover_period(run: Run, origin: int, used: int, remaining: int, expired: bool) -> None:
    loss = LossCarryover(origin, LossKind.NET_LOSS, BLUE, 1_000)
    use = run(make(100, carryovers=(loss,))).after_carryover.uses[0]
    assert (use.used, use.remaining, use.expired) == (used, remaining, expired)


def test_net_loss_does_not_reduce_separate_income(run: Run) -> None:
    losses = (
        LossCarryover(2025, LossKind.NET_LOSS, BLUE, 1_000_000),
        LossCarryover(2025, LossKind.CASUALTY_LOSS, BLUE, 1_000_000),
        LossCarryover(2025, LossKind.LISTED_STOCK, BLUE, 600_000),
        LossCarryover(2025, LossKind.FUTURES, BLUE, 50_000),
    )
    others = (
        OtherIncome(IncomeKind.LISTED_STOCK, 500_000),
        OtherIncome(IncomeKind.LISTED_DIVIDEND, 300_000),
        OtherIncome(IncomeKind.GENERAL_STOCK, 700_000),
        OtherIncome(IncomeKind.FUTURES, 200_000),
    )
    after = run(make(100_000, *others, carryovers=losses)).after_carryover
    assert [use.used for use in after.uses] == [100_000, 1_000_000, 600_000, 50_000]
    assert after.separate.sum() == 50_000


def test_blue_loss_is_carried_and_used_next_year(run: Run) -> None:
    first = run(make(-2_000_000, year=2026, return_type=BLUE))
    assert first.new_losses == (LossCarryover(2026, LossKind.NET_LOSS, BLUE, 2_000_000),)
    second = run(make(3_000_000, year=2027, return_type=WHITE, carryovers=first.new_losses))
    assert second.netting.total_income == 3_000_000
    assert second.after_carryover.comprehensive == 1_000_000
    assert second.after_carryover.deducted_from_comprehensive == 2_000_000
    assert not second.uses_loss_form


@pytest.mark.parametrize(
    "losses",
    [
        (LossCarryover(2026, LossKind.NET_LOSS, BLUE, 1),),
        (LossCarryover(2025, LossKind.NET_LOSS, WHITE, 1),),
        (LossCarryover(2025, LossKind.FUTURES, BLUE, 1),) * 2,
    ],
)
def test_invalid_carryover_is_rejected(run: Run, losses: tuple[LossCarryover, ...]) -> None:
    with pytest.raises(InputError):
        run(make(1_000_000, carryovers=losses))


# 所得控除


@pytest.mark.parametrize(
    ("own", "spouse", "birth", "expected", "special"),
    [
        (9_000_000, 620_000, date(1980, 1, 1), 380_000, False),
        (9_000_001, 620_000, date(1980, 1, 1), 260_000, False),
        (9_500_001, 620_000, date(1980, 1, 1), 130_000, False),
        (10_000_000, 620_000, date(1957, 1, 1), 160_000, False),
        (10_000_001, 0, date(1980, 1, 1), 0, False),
        (5_000_000, 0, date(1957, 1, 1), 480_000, False),
        (5_000_000, 0, date(1957, 1, 2), 380_000, False),
        (5_000_000, 620_001, date(1957, 1, 1), 380_000, True),
        (5_000_000, 1_330_000, date(1980, 1, 1), 30_000, True),
        (5_000_000, 1_330_001, date(1980, 1, 1), 0, False),
    ],
)
def test_spouse(run: Run, own: int, spouse: int, birth: date, expected: int, special: bool) -> None:
    family = (FamilyMember(Relation.SPOUSE, birth, income=spouse),)
    deductions = run(make(own, family=family)).deductions
    assert (deductions.spouse, deductions.special_spouse) == (expected, special)


@pytest.mark.parametrize(
    ("member", "expected"),
    [
        (FamilyMember(Relation.OTHER, date(2011, 1, 2)), (0, 0)),
        (FamilyMember(Relation.OTHER, date(2011, 1, 1)), (380_000, 0)),
        (FamilyMember(Relation.OTHER, date(2008, 1, 1)), (630_000, 0)),
        (FamilyMember(Relation.OTHER, date(2004, 1, 2)), (630_000, 0)),
        (FamilyMember(Relation.OTHER, date(2004, 1, 1)), (380_000, 0)),
        (FamilyMember(Relation.PARENT, date(1957, 1, 1)), (580_000, 0)),
        (FamilyMember(Relation.PARENT, date(1957, 1, 1), lives_together=False), (480_000, 0)),
        (FamilyMember(Relation.OTHER, date(1957, 1, 1)), (480_000, 0)),
        (FamilyMember(Relation.OTHER, date(2006, 1, 2), income=620_000), (630_000, 0)),
        (FamilyMember(Relation.OTHER, date(2006, 1, 2), income=620_001), (0, 630_000)),
        (FamilyMember(Relation.OTHER, date(2006, 1, 2), income=1_230_000), (0, 30_000)),
        (FamilyMember(Relation.OTHER, date(2006, 1, 2), income=1_230_001), (0, 0)),
        (FamilyMember(Relation.OTHER, date(1990, 1, 2), income=620_001), (0, 0)),
    ],
)
def test_relatives(run: Run, member: FamilyMember, expected: tuple[int, int]) -> None:
    deductions = run(make(5_000_000, family=(member,))).deductions
    assert (deductions.dependent, deductions.specific_relative) == expected


def test_disability(run: Run) -> None:
    family = (
        FamilyMember(Relation.SPOUSE, date(1980, 1, 1), disability=Disability.GENERAL),
        FamilyMember(Relation.OTHER, date(2020, 1, 1), disability=Disability.SPECIAL),
        FamilyMember(
            Relation.PARENT, date(1950, 1, 1), disability=Disability.SPECIAL, lives_together=False
        ),
        # 所得が上限を超える人は対象にならない
        FamilyMember(
            Relation.OTHER, date(1990, 1, 1), income=620_001, disability=Disability.SPECIAL
        ),
    )
    data = make(11_000_000, family=family)
    data = replace(data, taxpayer=replace(data.taxpayer, disability=Disability.GENERAL))
    expected = 270_000 + 270_000 + 750_000 + 400_000
    assert run(data).deductions.student_and_disability == expected


@pytest.mark.parametrize(
    ("year", "income", "declared", "expected"),
    [
        (2026, 5_000_000, Declared.SINGLE_PARENT, 350_000),
        (2027, 5_000_000, Declared.SINGLE_PARENT, 380_000),
        (2026, 5_000_001, Declared.SINGLE_PARENT, 0),
        (2026, 5_000_000, Declared.WIDOW, 270_000),
        (2026, 5_000_001, Declared.WIDOW, 0),
    ],
)
def test_single_parent_and_widow(
    run: Run, year: int, income: int, declared: Declared, expected: int
) -> None:
    data = make(income, year=year)
    data = replace(data, taxpayer=replace(data.taxpayer, declared=frozenset({declared})))
    assert run(data).deductions.widow_or_single_parent == expected


@pytest.mark.parametrize(
    ("year", "income", "expected"),
    [(2025, 850_000, 270_000), (2025, 850_001, 0), (2026, 890_000, 270_000), (2026, 890_001, 0)],
)
def test_working_student(run: Run, year: int, income: int, expected: int) -> None:
    data = make(income, year=year)
    student = replace(data.taxpayer, declared=frozenset({Declared.WORKING_STUDENT}))
    assert run(replace(data, taxpayer=student)).deductions.student_and_disability == expected


P = PremiumKind


@pytest.mark.parametrize(
    ("premiums", "with_child", "year", "expected"),
    [
        ({P.LIFE_NEW: 20_001}, False, 2026, 20_001),  # 20,000.5 を切り上げる
        ({P.LIFE_NEW: 80_000, P.LIFE_OLD: 100_000}, False, 2026, 50_000),
        ({P.LIFE_NEW: 80_000, P.LIFE_OLD: 20_000}, False, 2026, 40_000),
        ({P.LIFE_NEW: 20_000, P.LIFE_OLD: 10_000}, False, 2026, 30_000),
        ({P.LIFE_NEW: 120_000}, True, 2026, 60_000),
        ({P.LIFE_NEW: 120_000}, True, 2025, 40_000),
        ({P.LIFE_NEW: 120_000}, True, 2028, 40_000),
        ({P.LIFE_NEW: 40_000, P.LIFE_OLD: 100_000}, True, 2026, 60_000),
        ({P.PENSION_NEW: 120_000}, True, 2026, 40_000),
        (dict.fromkeys((P.LIFE_OLD, P.PENSION_OLD, P.MEDICAL_CARE), 200_000), False, 2026, 120_000),
    ],
)
def test_life_insurance(
    run: Run, premiums: dict[P, int], with_child: bool, year: int, expected: int
) -> None:
    family = (FamilyMember(Relation.OTHER, date(2020, 1, 1)),) if with_child else ()
    data = make(5_000_000, year=year, family=family, payments=Payments(premiums=premiums))
    assert run(data).deductions.life_insurance == expected


def test_earthquake_insurance(run: Run) -> None:
    payments = Payments(premiums={P.EARTHQUAKE: 40_000, P.OLD_LONG_TERM: 30_000})
    assert run(make(1, payments=payments)).deductions.earthquake_insurance == 50_000


@pytest.mark.parametrize(
    ("income", "medical", "expected"),
    [
        (5_000_000, Medical(300_000, 50_000), 150_000),
        (1_000_001, Medical(100_000), 49_999),  # 5% の 50,000.05 を切り上げる
        (5_000_000, Medical(100_000), 0),
        (5_000_000, Medical(3_000_000), 2_000_000),
        (5_000_000, Medical(12_001, self_medication=True), 1),
        (5_000_000, Medical(200_000, self_medication=True), 88_000),
    ],
)
def test_medical(run: Run, income: int, medical: Medical, expected: int) -> None:
    data = make(income, payments=Payments(medical=medical))
    assert run(data).deductions.medical == expected


def test_donation_is_limited_by_income(run: Run) -> None:
    payments = Payments(premiums={P.DONATION: 1_000_000})
    assert run(make(1_000_001, payments=payments)).deductions.donation == 398_000


def test_income_after_carryover_is_used_for_limits(run: Run) -> None:
    """寄附金控除の 40% は、繰越控除の後の総所得金額等から求める。"""
    data = make(
        3_000_000,
        payments=Payments(premiums={P.DONATION: 1_000_000}),
        carryovers=(LossCarryover(2025, LossKind.NET_LOSS, BLUE, 2_000_000),),
    )
    assert run(data).deductions.donation == 398_000


def test_casualty_excess_is_carried(run: Run) -> None:
    casualty = Casualty(loss=5_000_000, reimbursed=1_000_000)
    result = run(make(1_000_000, payments=Payments(casualty=casualty)))
    assert result.deductions.casualty == 3_900_000
    assert result.new_losses == (LossCarryover(2026, LossKind.CASUALTY_LOSS, WHITE, 2_900_000),)
    assert result.uses_loss_form
    assert result.tax.total == 0


# 税額


@pytest.mark.parametrize(
    ("income", "stock", "trust", "expected"),
    [
        # 基礎控除 62 万円の後の課税所得は、10,000,000 / 10,500,000 / 11,000,000
        (10_620_000, 1_000_000, 0, 100_000),
        (11_120_000, 1_000_000, 0, 50_000 + 25_000),
        (11_620_000, 1_000_000, 0, 50_000),
        # 投資信託から先に、1,000 万円を超える部分に当てる（No.1250 のパターン 2 と 3）
        (11_120_000, 1_000_000, 1_000_000, 100_000 + 12_500 + 25_000),
        (11_620_000 + 500_000, 1_000_000, 1_000_000, 50_000 + 25_000 + 25_000),
    ],
)
def test_dividend_credit(run: Run, income: int, stock: int, trust: int, expected: int) -> None:
    data = make(
        income - stock - trust,
        OtherIncome(IncomeKind.DIVIDEND, stock, credit=CreditKind.STOCK),
        OtherIncome(IncomeKind.DIVIDEND, trust, credit=CreditKind.INVESTMENT_TRUST),
    )
    assert run(data).tax.dividend_credit == expected


def test_dividend_credit_is_limited_to_tax(run: Run) -> None:
    dividend = OtherIncome(IncomeKind.DIVIDEND, 1_100_000, credit=CreditKind.STOCK)
    tax = run(make(0, dividend)).tax
    assert (tax.calculated, tax.dividend_credit, tax.total) == (3_000, 3_000, 0)


@pytest.mark.parametrize(("year", "limit"), [(2026, 330_000_000), (2027, 165_000_000)])
def test_high_income_is_not_supported(book: RuleBook, year: int, limit: int) -> None:
    assert calculate(make(limit, year=year), book).tax.total > 0
    with pytest.raises(UnsupportedError):
        calculate(make(limit + 1, year=year), book)


@pytest.mark.parametrize(
    ("withheld", "prepaid", "declared", "payable", "refundable"),
    [
        (0, 0, 49_600, 49_600, 0),
        (49_520, 0, 100, 100, 0),
        (49_521, 0, 0, 0, 0),
        (49_620, 0, 0, 0, 0),
        (49_621, 0, -1, 0, 1),
        (0, 60_000, 49_600, 0, 10_400),
        (0, 49_550, 49_600, 0, 0),
        (50_000, 10_000, -380, 0, 10_380),
    ],
)
def test_settlement(
    run: Run, withheld: int, prepaid: int, declared: int, payable: int, refundable: int
) -> None:
    """課税所得 972,000 円、税額 49,620 円の人の精算。"""
    data = make(2_012_000, prepaid=prepaid)
    data = replace(
        data, closing=replace(data.closing, withheld=withheld, unpaid_withheld=min(10, withheld))
    )
    found = run(data).settlement
    assert (found.declared, found.payable, found.refundable) == (declared, payable, refundable)
    assert found.unpaid_withheld == (min(10, withheld) if declared < 0 else 0)


# 検算と根拠


def test_mismatch_of_family_salary_is_reported(book: RuleBook) -> None:
    data = make(3_000_000, return_type=BLUE)
    data = replace(data, closing=replace(data.closing, family_salary=1))
    assert [p.code for p in calculate(data, book).problems] == ["family_salary"]


# 入力の誤りと、利用者に確かめてもらうこと


def test_every_input_error_is_reported(book: RuleBook) -> None:
    data = make(
        1_000_000,
        OtherIncome(IncomeKind.SALARY, -1, expense=1),
        family=(
            FamilyMember(Relation.SPOUSE, date(1985, 1, 1), income=-1),
            FamilyMember(Relation.SPOUSE, date(1985, 1, 1)),
        ),
        carryovers=(LossCarryover(2026, LossKind.NET_LOSS, WHITE, 1),),
        prepaid=-1,
        taxpayer=Taxpayer(
            date(1980, 1, 1), declared=frozenset({Declared.WIDOW, Declared.SINGLE_PARENT})
        ),
    )
    with pytest.raises(InputError) as caught:
        calculate(data, book)
    assert [(f.code, f.index) for f in caught.value.findings] == [
        ("tax_prepayment", None),
        ("other_income", 0),
        ("family_member", 0),
        ("other_income", 0),
        ("loss_carryover", 0),
        ("loss_carryover", 0),
        ("spouse", None),
        ("declared", None),
    ]


def blue_employee(birth: date, months: int) -> ReturnInput:
    member = FamilyMember(Relation.OTHER, birth, family_employee=True, worked_months=months)
    return make(3_000_000, return_type=BLUE, family=(member,))


def test_age_of_a_blue_family_employee(run: Run) -> None:
    # 12 月 31 日現在で 15 歳
    assert run(blue_employee(date(2011, 12, 31), 12)).confirmations == ()
    with pytest.raises(InputError, match="15 歳"):
        run(blue_employee(date(2012, 1, 2), 12))


@pytest.mark.parametrize(("months", "expected"), [(7, []), (6, [0])])
def test_short_work_of_a_blue_family_employee(run: Run, months: int, expected: list[int]) -> None:
    """開業した年などの例外があるので、止めずに確かめてもらう。"""
    found = run(blue_employee(date(1990, 1, 1), months)).confirmations
    assert [f.index for f in found] == expected


def test_blue_deduction_options(book: RuleBook) -> None:
    def options(year: int, *, double_entry: bool, books: ElectronicBooks) -> list[object]:
        data = make(1, year=year, return_type=BLUE, revenue_two_years_ago=1)
        data = replace(
            data,
            closing=replace(data.closing, double_entry=double_entry),
            electronic_books=books,
        )
        return [(o.missing, o.limit) for o in blue_deduction_options(data, book)]

    entry, books = BlueCondition.DOUBLE_ENTRY, BlueCondition.ELECTRONIC_BOOKS
    none, superior = ElectronicBooks.NONE, ElectronicBooks.SUPERIOR
    assert options(2026, double_entry=True, books=none) == []
    assert options(2026, double_entry=False, books=none) == [((entry,), 650_000)]
    assert options(2027, double_entry=True, books=none) == [((books,), 750_000)]
    assert options(2027, double_entry=True, books=superior) == []
    assert options(2027, double_entry=False, books=none) == [
        ((entry,), 650_000),
        ((entry, books), 750_000),
    ]
    assert blue_deduction_options(make(1), book) == ()


def test_canonical_json_does_not_depend_on_order() -> None:
    declared = [Declared.WIDOW, Declared.WORKING_STUDENT]
    first, second = (
        canonical_json(make(1, taxpayer=Taxpayer(date(1980, 1, 1), declared=frozenset(d))))
        for d in (declared, declared[::-1])
    )
    assert first == second
    assert '"declared":["WIDOW","WORKING_STUDENT"]' in first


def test_steps_show_rules_and_sources(run: Run) -> None:
    steps = {step.formula: step for step in run(make(3_000_000)).steps}
    basic = steps["基礎控除"]
    assert (basic.inputs, basic.result) == ({"基準の額": 3_000_000}, 1_040_000)
    rule = basic.rules[0]
    assert (rule.code, rule.valid_from, rule.valid_to) == (
        "basic_deduction",
        date(2026, 1, 1),
        date(2027, 12, 31),
    )
    assert rule.source_url.startswith("https://")
    assert rule.values["amount"] == 1_040_000


@pytest.mark.parametrize(
    "data",
    [
        make(1, OtherIncome(IncomeKind.SALARY, 1, 1)),
        make(1, OtherIncome(IncomeKind.SALARY, -1)),
        make(1, OtherIncome(IncomeKind.SALARY, 1, withheld=1, unpaid_withheld=2)),
        make(1, prepaid=-1),
    ],
)
def test_invalid_amounts_are_rejected(book: RuleBook, data: ReturnInput) -> None:
    with pytest.raises(InputError):
        calculate(data, book)
