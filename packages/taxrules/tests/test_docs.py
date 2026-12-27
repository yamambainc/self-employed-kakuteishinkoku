"""YAML の値を、正本の docs/tax の表と照合する。"""

from __future__ import annotations

import re
from datetime import date
from fractions import Fraction
from pathlib import Path

import pytest
from arithmetic import Ratio
from taxrules import (
    AcquisitionDate,
    Basis,
    PaymentDate,
    RuleBook,
    TaxYear,
    TransactionDate,
    codes,
    read_rules,
)
from taxrules.codes import RuleCode

DOCS = Path(__file__).parents[3] / "docs" / "tax"
BOOK = RuleBook(read_rules())
MAN = 10_000


def table(page: str, header: str) -> list[list[str]]:
    """見出しの行が header で始まる表の、中身の行。"""
    lines = (DOCS / page).read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(header))
    rows = []
    for line in lines[start + 2 :]:
        if not line.startswith("|"):
            break
        rows.append([cell.strip() for cell in line.strip().strip("|").split("|")])
    return rows


def yen(text: str) -> int:
    """「48万円」「2.5万円」「427,500円」を円にする。"""
    if both := re.search(r"(\d+)億([\d,]+)万円", text):
        return int(both[1]) * 10_000 * MAN + int(both[2].replace(",", "")) * MAN
    match = re.search(r"([\d,.]+)(億|万)?円", text)
    assert match, text
    scale = {"億": 100_000_000, "万": MAN, None: 1}[match[2]]
    value = Fraction(match[1].replace(",", "")) * scale
    assert value.denominator == 1
    return int(value)


def band(text: str) -> tuple[int, int | None]:
    """「A超B以下」「A以上B未満」を、以上と未満の組にする。"""
    lower, upper = 0, None
    for amount, word in re.findall(r"([\d,.]+(?:億|万)?円)(超|以下|以上|未満)", text):
        value = yen(amount)
        match word:
            case "超":
                lower = value + 1
            case "以上":
                lower = value
            case "以下":
                upper = value + 1
            case "未満":
                upper = value
    return lower, upper


def edges(text: str) -> list[int]:
    lower, upper = band(text)
    return [lower, lower + 1, upper - 1 if upper else lower + 10**8]


def percent(text: str) -> Fraction:
    match = re.search(r"([\d.]+)%", text)
    assert match, text
    return Fraction(match[1]) / 100


def exact(ratio: Ratio) -> Fraction:
    return Fraction(ratio.num, ratio.den)


def value[B: Basis](code: RuleCode[B], on: B, base: int, key1: str = "", key2: str = "") -> int:
    return BOOK.find(code, on).calculate(base, key1, key2)


def dated(text: str) -> tuple[date, date]:
    start, _, end = text.partition("〜")
    return (
        date.fromisoformat(start.strip()),
        date(9999, 12, 31) if "定めなし" in end else date.fromisoformat(end.strip()),
    )


def test_consumption_tax_rate() -> None:
    keys = {
        "標準税率": "STANDARD",
        "軽減税率（飲食料品）": "REDUCED_FOOD",
        "飲食料品の特例税率": "REDUCED_FOOD",
        "軽減税率（定期購読の新聞）": "REDUCED_NEWSPAPER",
    }
    rows = table("consumption-tax/rates.md", "| 区分 | 適用期間")
    assert len(rows) == 5
    for name, period, *rates in rows:
        for day in dated(period):
            found = BOOK.find(codes.CONSUMPTION_TAX_RATE, TransactionDate(day))
            for key2, rate in zip(("TOTAL", "NATIONAL", "LOCAL"), rates, strict=True):
                assert exact(found.ratio(keys[name], key2)) == percent(rate)


def test_transitional_credit_ratio() -> None:
    rows = table("consumption-tax/purchase-credit.md", "| 適用開始日")
    assert len(rows) == 5
    for start, end, rate in rows:
        for day in dated(f"{start}〜{end}"):
            found = BOOK.find(codes.TRANSITIONAL_CREDIT_RATIO, TransactionDate(day))
            assert exact(found.ratio()) == percent(rate)
            assert day in (found.valid_from, found.valid_to)


def test_deemed_purchase_ratio() -> None:
    rows = table("consumption-tax/simplified.md", "| 区分 | 事業")
    assert len(rows) == 6
    for name, _, rate in rows:
        found = BOOK.find(codes.DEEMED_PURCHASE_RATIO, TaxYear(2026)).ratio(f"TYPE_{name[1]}")
        assert exact(found) == percent(rate)


def test_basic_deduction() -> None:
    rows = table("income-tax/basic-deduction.md", "| 合計所得金額")
    assert len(rows) == 9
    for income, *amounts in rows:
        for years, amount in zip(((2025,), (2026, 2027), (2028, 2040)), amounts, strict=True):
            for year in years:
                for base in edges(income):
                    assert value(codes.BASIC_DEDUCTION, TaxYear(year), base) == yen(amount)


def test_income_tax_rate() -> None:
    rows = table("income-tax/calculation.md", "| 課税所得㉛")
    assert len(rows) == 7
    for income, rate, deduction in rows:
        for taxable in map(yen, re.findall(r"[\d,]+円", income)):
            expected = taxable * percent(rate) - yen(deduction)
            assert value(codes.INCOME_TAX_RATE, TaxYear(2026), taxable) == expected


def test_surtax_rates() -> None:
    rows = table("income-tax/calculation.md", "| 税 | 期間")
    assert len(rows) == 3
    for name, period, rate in rows:
        match = re.search(r"（(.+)）", period)
        assert match
        code = (
            codes.RECONSTRUCTION_INCOME_TAX_RATE
            if name.startswith("復興")
            else codes.DEFENSE_INCOME_TAX_RATE
        )
        for day in dated(match[1]):
            assert exact(BOOK.find(code, TaxYear(day.year)).ratio()) == percent(rate)


SPOUSE_LIMITS = {2025: 58 * MAN, 2026: 62 * MAN}


@pytest.mark.parametrize("year", [2025, 2026, 2030])
def test_spouse_deduction(year: int) -> None:
    rows = table("income-tax/personal-deductions.md", "| 配偶者の合計所得金額")
    assert len(rows) == 11
    for income, *amounts in rows:
        if year == 2025:
            income = income.replace("62万円", "58万円")
        elderly = "70歳" in income
        kinds = ["ELDERLY"] if elderly else ["GENERAL"]
        if "超" in income:
            kinds.append("ELDERLY")
        for key2, amount in zip(("UP_TO_9M", "UP_TO_9_5M", "UP_TO_10M"), amounts, strict=True):
            for key1 in kinds:
                for base in edges(income):
                    assert value(codes.SPOUSE_DEDUCTION, TaxYear(year), base, key1, key2) == yen(
                        amount
                    )


@pytest.mark.parametrize("year", [2025, 2026, 2030])
def test_specific_relative_deduction(year: int) -> None:
    rows = table("income-tax/personal-deductions.md", "| 特定親族の合計所得金額")
    pairs = [pair for a, b, c, d in rows for pair in ((a, b), (c, d)) if pair[0]]
    assert len(pairs) == 9
    for income, amount in pairs:
        if year == 2025:
            income = income.replace("62万円", "58万円")
        for base in edges(income):
            found = value(codes.SPECIFIC_RELATIVE_DEDUCTION, TaxYear(year), base)
            assert found == yen(amount)


def test_income_limits() -> None:
    rows = table("income-tax/personal-deductions.md", "| 要件 | 令和7年分")
    keys = ("DEPENDENT", "SINGLE_PARENT_CHILD", "WORKING_STUDENT")
    for key, (_, *amounts) in zip(keys, rows, strict=True):
        for year, amount in zip((2025, 2026), amounts, strict=True):
            found = BOOK.find(codes.DEPENDENT_INCOME_LIMIT, TaxYear(year)).amount(key)
            assert found == yen(amount)


def test_dependent_deduction() -> None:
    rows = table("income-tax/personal-deductions.md", "| 区分 | 年齢")
    keys = ("GENERAL", "SPECIFIC", "ELDERLY", "ELDERLY_LIVING_TOGETHER")
    for key, (_, _, amount) in zip(keys, rows, strict=True):
        assert value(codes.DEPENDENT_DEDUCTION, TaxYear(2026), 0, key) == yen(amount)


def test_personal_deduction() -> None:
    rows = table("income-tax/personal-deductions.md", "| 控除 | 控除額 | 本人")
    keys = (
        ("SINGLE_PARENT", 2026),
        ("SINGLE_PARENT", 2027),
        ("WIDOW", 2026),
        ("WORKING_STUDENT", 2026),
        ("DISABLED", 2026),
        ("SPECIAL_DISABLED", 2026),
        ("SPECIAL_DISABLED_LIVING_TOGETHER", 2026),
    )
    for (key, year), (_, amount, limit) in zip(keys, rows, strict=True):
        assert BOOK.find(codes.PERSONAL_DEDUCTION, TaxYear(year)).amount(key) == yen(amount)
        if key in ("SINGLE_PARENT", "WIDOW"):
            limits = BOOK.find(codes.PERSONAL_DEDUCTION_INCOME_LIMIT, TaxYear(year))
            assert limits.amount(key) == yen(limit)


def expected_insurance(formula: str, paid: int) -> Fraction:
    if formula == "全額":
        return Fraction(paid)
    if match := re.fullmatch(r"支払額×1/(\d)＋([\d.]+万円)", formula):
        return Fraction(paid, int(match[1])) + yen(match[2])
    return Fraction(yen(formula))


@pytest.mark.parametrize(
    ("nth", "key", "year"),
    [(0, "NEW", 2026), (1, "OLD", 2026), (2, "NEW_LIFE_WITH_CHILD", 2026), (0, "NEW", 2025)],
)
def test_life_insurance_deduction(nth: int, key: str, year: int) -> None:
    text = (DOCS / "income-tax/insurance-and-other-deductions.md").read_text(encoding="utf-8")
    block = text.split("| 支払保険料 | 控除額 |\n|---|---|\n")[nth + 1].split("\n\n")[0]
    rows = [[c.strip() for c in line.strip("|").split("|")] for line in block.splitlines()]
    assert len(rows) == 4
    for paid_text, formula in rows:
        for paid in edges(paid_text):
            expected = expected_insurance(formula, paid)
            found = value(codes.LIFE_INSURANCE_DEDUCTION, TaxYear(year), paid, key)
            assert found == -(-expected.numerator // expected.denominator)


def salary_deduction(formula: str, salary: int) -> Fraction:
    if match := re.fullmatch(r"収入×(\d+%)＋(\d+万円)", formula):
        return salary * percent(match[1]) + yen(match[2])
    return Fraction(yen(formula))


@pytest.mark.parametrize(("year", "column"), [(2025, 1), (2026, 2), (2027, 2)])
def test_salary_income(year: int, column: int) -> None:
    rows = table("other-income/aggregate.md", "| 給与の収入金額")
    assert len(rows) == 6
    for row in rows:
        lower, upper = band(row[0])
        for salary in (lower, (lower + (upper or lower + MAN)) // 2, (upper or lower + 2) - 1):
            expected = max(Fraction(0), salary - salary_deduction(row[column], salary))
            found = value(codes.SALARY_INCOME, TaxYear(year), salary)
            # 660 万円未満は、別表第五の階級の分だけ式より小さくなる
            gap = expected - found
            assert 0 <= gap < (1 if salary >= 660 * MAN else 4000)


def salary_formulas() -> list[tuple[int, str, str]]:
    """「別表第五と同じ結果になる式」の 2 つの表。"""
    text = (DOCS / "other-income/aggregate.md").read_text(encoding="utf-8")
    parts = text.split("別表第五と同じ結果になる式（令和")[1:]
    assert [part[: part.index("年分")] for part in parts] == ["8", "10"]
    rows = []
    for year, part in zip((2026, 2028), parts, strict=True):
        for line in part.split("|---|---|\n")[1].split("\n\n")[0].splitlines():
            income, formula = (cell.strip() for cell in line.strip("|").split("|"))
            rows.append((year, income, formula))
    return rows


def test_salary_income_formula() -> None:
    rows = salary_formulas()
    assert len(rows) == 3 + 6
    for year, salary_range, formula in rows:
        for salary in map(yen, re.findall(r"[\d,]+円", salary_range)):
            if formula.startswith("A−"):
                expected = Fraction(salary - yen(formula))
            elif match := re.fullmatch(r"B×([\d.]+)−([\d,]+円)", formula):
                expected = salary // 4000 * 1000 * Fraction(match[1]) - yen(match[2])
            else:
                expected = Fraction(yen(formula))
            assert value(codes.SALARY_INCOME, TaxYear(year), salary) == expected


def test_old_straight_line_rate() -> None:
    rows = table("depreciation/old-straight-line-rates.md", "| 年数")
    pairs = {row[i]: row[i + 1] for row in rows for i in range(0, 8, 2) if row[i]}
    assert {int(years) for years in pairs} == set(range(2, 101))
    found = BOOK.find(codes.OLD_STRAIGHT_LINE_RATE, AcquisitionDate(date(2026, 4, 1)))
    assert len(found.rows) == 99
    for years, rate in pairs.items():
        assert exact(found.ratio(years)) == Fraction(rate)


def test_rounding_decided_by_design() -> None:
    page = DOCS.parent / "design" / "shared" / "arithmetic.md"
    rows = re.findall(r"^\|[^|]+\| `(\w+)` \| `(\w+)` \|$", page.read_text(encoding="utf-8"), re.M)
    assert len(rows) == 10
    rules = {rule.code: rule for rule in read_rules()}
    for code, rounding in rows:
        assert (rules[code].rounding, rules[code].rounding_unit) == (rounding, 1)


def test_public_pension_income() -> None:
    rows = table("other-income/aggregate.md", "| 収入（A） | 65歳未満")
    assert len(rows) == 6
    for revenue, *formulas in rows:
        for key, formula in zip(("UNDER_65", "AGE_65_OR_OVER"), formulas, strict=True):
            match = re.fullmatch(r"A(?:×(\d+%))?−([\d.]+万円)", formula)
            assert match
            for base in edges(revenue):
                expected = base * (percent(match[1]) if match[1] else 1) - yen(match[2])
                if expected < 0:
                    continue
                found = value(codes.PUBLIC_PENSION_INCOME, TaxYear(2026), base, key)
                assert found == expected // 1


def test_withholding_tax() -> None:
    rows = table("income-tax/withholding.md", "| 1回の支払金額")
    assert rows == [
        ["100万円以下", "A×10.21%"],
        ["100万円超", "（A−100万円）×20.42%＋102,100円"],
    ]
    on = PaymentDate(date(2026, 4, 1))
    assert value(codes.WITHHOLDING_TAX, on, 100_000) == 10_210
    assert value(codes.WITHHOLDING_TAX, on, 1_000_000) == 102_100
    assert value(codes.WITHHOLDING_TAX, on, 1_000_001) == 102_100
    assert value(codes.WITHHOLDING_TAX, on, 1_500_000) == 204_200


def test_depreciation_rates() -> None:
    rows = table("depreciation/rates.md", "| 耐用年数")
    assert [int(row[0]) for row in rows] == list(range(2, 51))
    on = AcquisitionDate(date(2026, 4, 1))
    straight = BOOK.find(codes.STRAIGHT_LINE_RATE, on)
    declining = BOOK.find(codes.DECLINING_BALANCE_RATE, on)
    assert len(straight.rows) == 49
    assert len(declining.rows) == 49 + 48 + 48
    for years, *rates in rows:
        assert exact(straight.ratio(years)) == Fraction(rates[0])
        for key, rate in zip(("RATE", "REVISED_RATE", "GUARANTEE_RATE"), rates[1:], strict=True):
            if rate != "—":
                assert exact(declining.ratio(key, years)) == Fraction(rate)


def test_small_assets() -> None:
    rows = table("depreciation/small-assets.md", "| 方法 | 取得価額")
    assert [yen(row[1].split("以上")[-1]) for row in rows] == [100_000, 200_000, 300_000, 400_000]
    limits = BOOK.find(codes.SMALL_ASSET_LIMIT, AcquisitionDate(date(2026, 1, 1)))
    assert (limits.amount("EXPENSE"), limits.amount("LUMP_SUM_3Y")) == (100_000, 200_000)
    for *_, period in rows[2:]:
        limit = yen(next(row[1] for row in rows if row[-1] == period).split("以上")[-1])
        for day in dated(period):
            found = BOOK.find(codes.SMALL_ASSET_SPECIAL_LIMIT, AcquisitionDate(day))
            assert (found.amount("UNIT"), found.amount("ANNUAL")) == (limit, 3_000_000)
    employees = table("depreciation/small-assets.md", "| 取得日 | 従業員数")
    for day, (_, people) in zip((date(2026, 3, 31), date(2026, 4, 1)), employees, strict=True):
        found = BOOK.find(codes.SMALL_ASSET_SPECIAL_LIMIT, AcquisitionDate(day))
        assert f"{found.amount('EMPLOYEES')}人以下" == people


def test_blue_special_deduction() -> None:
    rows = table("blue-return/special-deduction.md", "| 要件の組み合わせ")
    keys = (
        ("E_FILED", "SUPERIOR"),
        ("E_FILED", "SEAMLESS"),
        ("E_FILED", "NONE"),
        ("PAPER", "SUPERIOR"),
        ("PAPER", "NONE"),
        ("LATE", "NONE"),
        ("SIMPLE", "NONE"),
        ("SIMPLE_OVER_LIMIT", "NONE"),
    )
    for key, (_, *amounts) in zip(keys, rows, strict=True):
        for years, amount in zip(((2020, 2026), (2027, 2040)), amounts, strict=True):
            expected = 0 if amount == "控除なし" else yen(amount)
            for year in years:
                found = BOOK.find(codes.BLUE_SPECIAL_DEDUCTION, TaxYear(year))
                assert found.amount(*key) == expected


def test_consumption_tax_special() -> None:
    rows = table("consumption-tax/calculation.md", "| 方式 | 差し引く")
    for name, key, first, last in (
        ("2割特例", "TWENTY_PERCENT", 2023, 2026),
        ("3割特例", "THIRTY_PERCENT", 2027, 2028),
    ):
        rate = next(row[1] for row in rows if row[0] == name)
        for year in (first, last):
            found = BOOK.find(codes.CONSUMPTION_TAX_SPECIAL_RATIO, TaxYear(year))
            assert exact(found.ratio(key)) == percent(rate)
    assert BOOK.find_optional(codes.CONSUMPTION_TAX_SPECIAL_RATIO, TaxYear(2029)) is None


@pytest.mark.parametrize(
    ("code", "key", "page", "pattern"),
    [
        (codes.SMALL_PURCHASE_LIMIT, "PURCHASE", "consumption-tax/purchase-credit.md", "税込{}未満の課税仕入れ"),
        (codes.SMALL_PURCHASE_LIMIT, "BASE_PERIOD_SALES", "consumption-tax/purchase-credit.md", "基準期間の課税売上高が{}以下"),
        (codes.SMALL_PURCHASE_LIMIT, "SPECIFIED_PERIOD_SALES", "consumption-tax/purchase-credit.md", "特定期間の課税売上高が{}以下"),
        (codes.LEDGER_ONLY_PURCHASE_LIMIT, "PUBLIC_TRANSPORT", "consumption-tax/purchase-credit.md", "税込{}未満の公共交通機関"),
        (codes.LEDGER_ONLY_PURCHASE_LIMIT, "VENDING_MACHINE", "consumption-tax/purchase-credit.md", "税込{}未満の自動販売機"),
        (codes.TRANSITIONAL_CREDIT_PARTNER_LIMIT, "", "consumption-tax/purchase-credit.md", "令和8年分までは{}"),
        (codes.CONSUMPTION_TAX_LIABILITY_LIMIT, "BASE_PERIOD_SALES", "consumption-tax/taxable-status.md", "基準期間の課税売上高が{}を超える"),
        (codes.CONSUMPTION_TAX_LIABILITY_LIMIT, "SPECIFIED_PERIOD_SALES", "consumption-tax/taxable-status.md", "特定期間の課税売上高が{}を超える"),
        (codes.CONSUMPTION_TAX_LIABILITY_LIMIT, "SPECIFIED_PERIOD_SALARY", "consumption-tax/calculation.md", "給与等の支払額が、どちらも{}を超える"),
        (codes.SIMPLIFIED_TAX_SALES_LIMIT, "BASE_PERIOD_SALES", "consumption-tax/simplified.md", "課税売上高が{}以下"),
        (codes.FULL_INPUT_CREDIT_CONDITION, "TAXABLE_SALES", "consumption-tax/calculation.md", "課税売上高が{}以下"),
        (codes.FAMILY_EMPLOYEE_DEDUCTION, "SPOUSE", "white-return/rules.md", "配偶者は{}"),
        (codes.FAMILY_EMPLOYEE_DEDUCTION, "OTHER", "white-return/rules.md", "そのほかの親族は{}"),
        (codes.LIFE_INSURANCE_DEDUCTION_LIMIT, "TOTAL", "income-tax/insurance-and-other-deductions.md", "3つの区分の合計は{}"),
        (codes.LIFE_INSURANCE_DEDUCTION_LIMIT, "NEW_AND_OLD", "income-tax/insurance-and-other-deductions.md", "区分ごとに合計して{}"),
        (codes.LIFE_INSURANCE_DEDUCTION_LIMIT, "NEW_AND_OLD_LIFE_WITH_CHILD", "income-tax/insurance-and-other-deductions.md", "令和9年分に限り{}を上限"),
        (codes.EARTHQUAKE_INSURANCE_DEDUCTION_LIMIT, "", "income-tax/insurance-and-other-deductions.md", "- 合計は{}を上限"),
        (codes.MEDICAL_EXPENSE_DEDUCTION, "FLOOR_AMOUNT", "income-tax/insurance-and-other-deductions.md", "− {}と総所得金額等の5%"),
        (codes.MEDICAL_EXPENSE_DEDUCTION, "LIMIT", "income-tax/insurance-and-other-deductions.md", "少ない方`。上限{}"),
        (codes.SELF_MEDICATION_DEDUCTION, "FLOOR_AMOUNT", "income-tax/insurance-and-other-deductions.md", "− {}`。上限88,000円"),
        (codes.SELF_MEDICATION_DEDUCTION, "LIMIT", "income-tax/insurance-and-other-deductions.md", "− 12,000円`。上限{}"),
        (codes.DONATION_DEDUCTION, "FLOOR_AMOUNT", "income-tax/insurance-and-other-deductions.md", "総所得金額等の40%の少ない方) − {}"),
        (codes.CASUALTY_LOSS_DEDUCTION, "DISASTER_FLOOR_AMOUNT", "income-tax/insurance-and-other-deductions.md", "災害関連支出の額 − {}"),
        (codes.SALARY_INCOME_ADJUSTMENT, "SALARY_CAP", "other-income/aggregate.md", "(収入（上限{}）"),
        (codes.SALARY_INCOME_ADJUSTMENT, "SALARY_FLOOR", "other-income/aggregate.md", "上限1,000万円） − {}"),
        (codes.SALARY_INCOME_ADJUSTMENT, "PENSION_COMBINED_CAP", "other-income/aggregate.md", "`給与所得（上限{}）"),
        (codes.SALARY_INCOME_ADJUSTMENT, "PENSION_COMBINED_FLOOR", "other-income/aggregate.md", "公的年金等の雑所得（上限10万円） − {}"),
        (codes.SPECIAL_INCOME_DEDUCTION, "OCCASIONAL", "other-income/aggregate.md", "収入−支出−特別控除（最高{}）"),
        (codes.SPECIAL_INCOME_DEDUCTION, "TRANSFER", "other-income/aggregate.md", "譲渡費用−特別控除（最高{}）"),
    ],
)  # fmt: skip
def test_amounts_in_text(code: RuleCode[Basis], key: str, page: str, pattern: str) -> None:
    text = (DOCS / page).read_text(encoding="utf-8")
    before, after = pattern.split("{}")
    match = re.search(re.escape(before) + r"([\d,.]+(?:億|万)?円)" + re.escape(after), text)
    assert match, pattern
    on = code.basis.of(date(2026, 6, 1))
    assert BOOK.find(code, on).amount(key) == yen(match[1])


@pytest.mark.parametrize(
    ("code", "key", "page", "pattern"),
    [
        (codes.FULL_INPUT_CREDIT_CONDITION, "TAXABLE_SALES_RATIO", "consumption-tax/calculation.md", "課税売上割合が{}以上"),
        (codes.DEEMED_PURCHASE_RATIO, "MAJOR_TYPE_CONDITION", "consumption-tax/simplified.md", "全体の{}以上"),
        (codes.BAD_DEBT_ALLOWANCE_RATIO, "GENERAL", "business-income/recognition.md", "残高の{}（金融業"),
        (codes.BAD_DEBT_ALLOWANCE_RATIO, "FINANCE", "business-income/recognition.md", "（金融業は{}）"),
        (codes.MEDICAL_EXPENSE_DEDUCTION, "FLOOR_INCOME_RATIO", "income-tax/insurance-and-other-deductions.md", "10万円と総所得金額等の{}"),
        (codes.DONATION_DEDUCTION, "INCOME_RATIO", "income-tax/insurance-and-other-deductions.md", "寄附金の合計と総所得金額等の{}"),
        (codes.CASUALTY_LOSS_DEDUCTION, "INCOME_RATIO", "income-tax/insurance-and-other-deductions.md", "総所得金額等 × {}"),
        (codes.SALARY_INCOME_ADJUSTMENT, "SALARY_RATIO", "other-income/aggregate.md", "850万円) × {}"),
        (codes.USED_ASSET_LIFE, "CAPITAL_EXPENDITURE_LIMIT", "depreciation/useful-lives.md", "取得価額の{}を超える"),
    ],
)  # fmt: skip
def test_ratios_in_text(code: RuleCode[Basis], key: str, page: str, pattern: str) -> None:
    text = (DOCS / page).read_text(encoding="utf-8")
    before, after = pattern.split("{}")
    match = re.search(re.escape(before) + r"([\d.]+%)" + re.escape(after), text)
    assert match, pattern
    on = code.basis.of(date(2026, 6, 1))
    assert exact(BOOK.find(code, on).ratio(key)) == percent(match[1])


@pytest.mark.parametrize(
    ("code", "key", "page", "sentence", "expected"),
    [
        (codes.SEPARATE_INCOME_TAX_RATE, "FUTURES", "other-income/separate.md", "どれも所得税15%", Fraction(15, 100)),
        (codes.LOCAL_CONSUMPTION_TAX_RATIO, "", "consumption-tax/calculation.md", "差引税額 × 22/78", Fraction(22, 78)),
        (codes.HALF_TAXATION_RATIO, "", "other-income/aggregate.md", "長期の総合譲渡所得は2分の1", Fraction(1, 2)),
        (codes.LUMP_SUM_ASSET_RATIO, "", "depreciation/small-assets.md", "取得価額の合計 ÷ 3", Fraction(1, 3)),
        (codes.USED_ASSET_LIFE, "EXPIRED", "depreciation/useful-lives.md", "法定耐用年数 × 0.2", Fraction(1, 5)),
        (codes.USED_ASSET_LIFE, "ELAPSED", "depreciation/useful-lives.md", "経過年数 × 0.8", Fraction(4, 5)),
        (codes.PRIVATE_USE_REDUCTION, "COST", "depreciation/use-and-disposal.md", "取得価額 × 0.9", Fraction(9, 10)),
        (codes.PRIVATE_USE_REDUCTION, "LIMIT", "depreciation/use-and-disposal.md", "取得価額の95%を上限", Fraction(95, 100)),
        (codes.PRIVATE_USE_REDUCTION, "LIFE", "depreciation/use-and-disposal.md", "法定耐用年数の1.5倍", Fraction(3, 2)),
    ],
)  # fmt: skip
def test_other_ratios(
    code: RuleCode[Basis], key: str, page: str, sentence: str, expected: Fraction
) -> None:
    assert sentence in (DOCS / page).read_text(encoding="utf-8")
    assert exact(BOOK.find(code, code.basis.of(date(2026, 6, 1))).ratio(key)) == expected


@pytest.mark.parametrize(
    ("code", "key", "page", "sentence", "expected"),
    [
        (codes.LOSS_CARRYOVER_YEARS, "NET_LOSS", "income-tax/losses.md", "| 青色申告 | 全額 | 翌年以後3年間 |", 3),
        (codes.LOSS_CARRYOVER_YEARS, "LISTED_STOCK", "other-income/separate.md", "損失が生じた年の翌年以後3年間、上場株式等", 3),
        (codes.LOSS_CARRYOVER_YEARS, "FUTURES", "other-income/separate.md", "損失が生じた年の翌年以後3年間、先物取引", 3),
        (codes.LOSS_CARRYOVER_YEARS, "CASUALTY_LOSS", "income-tax/insurance-and-other-deductions.md", "雑損失といい、翌年以後3年間繰り越せる", 3),
        (codes.DEPRECIATION_FINAL_BOOK_AMOUNT, "TANGIBLE", "depreciation/methods.md", "未償却残高が1円になるまで", 1),
        (codes.DEPRECIATION_FINAL_BOOK_AMOUNT, "INTANGIBLE", "depreciation/methods.md", "0円になるまで", 0),
        (codes.USED_ASSET_LIFE, "MINIMUM_YEARS", "depreciation/useful-lives.md", "2年未満になったら2年とする", 2),
        (codes.DEFERRED_ASSET_MONTHS, "", "business-income/expenses.md", "開業費 ÷ 60", 60),
    ],
)  # fmt: skip
def test_other_amounts(
    code: RuleCode[Basis], key: str, page: str, sentence: str, expected: int
) -> None:
    assert sentence in (DOCS / page).read_text(encoding="utf-8")
    assert BOOK.find(code, code.basis.of(date(2026, 6, 1))).amount(key) == expected


def test_public_pension_addition() -> None:
    text = (DOCS / "other-income/aggregate.md").read_text(encoding="utf-8")
    assert "1,000万円超2,000万円以下なら、所得金額に10万円を足す。2,000万円超なら20万円" in text
    found = [
        value(codes.PUBLIC_PENSION_INCOME_ADDITION, TaxYear(2026), base)
        for base in (10_000_000, 10_000_001, 20_000_000, 20_000_001)
    ]
    assert found == [0, 100_000, 100_000, 200_000]


def test_dividend_credit() -> None:
    text = (DOCS / "other-income/aggregate.md").read_text(encoding="utf-8")
    assert "配当所得の10%を税額から引く。課税総所得金額等が1,000万円を超える部分は5%" in text
    rates = BOOK.find(codes.DIVIDEND_CREDIT_RATIO, TaxYear(2026))
    for base, percentage in ((10_000_000, 10), (10_000_001, 5)):
        stock = exact(rates.at(base, "STOCK").require_ratio())
        assert stock == Fraction(percentage, 100)
        assert exact(rates.at(base, "INVESTMENT_TRUST").require_ratio()) == stock / 2


def test_earthquake_insurance() -> None:
    text = (DOCS / "income-tax/insurance-and-other-deductions.md").read_text(encoding="utf-8")
    assert "地震保険料は、支払った全額を5万円まで控除する" in text
    assert "1万円以下なら全額、1万円超なら `支払額 × 1/2 + 5,000円`（上限1万5,000円）" in text
    on = TaxYear(2026)
    for paid in (0, 49_999, 50_000, 50_001, 90_000):
        assert value(codes.EARTHQUAKE_INSURANCE_DEDUCTION, on, paid, "EARTHQUAKE") == min(
            paid, 50_000
        )
    old = [
        value(codes.EARTHQUAKE_INSURANCE_DEDUCTION, on, paid, "OLD_LONG_TERM")
        for paid in (10_000, 10_001, 19_999, 20_000, 20_001)
    ]
    assert old == [10_000, 10_001, 15_000, 15_000, 15_000]


def test_depreciation_method() -> None:
    kinds = {
        "建物": ["BUILDING"],
        "建物附属設備・構築物": ["BUILDING_FIXTURES", "STRUCTURE"],
        "機械装置・車両運搬具・工具器具備品": ["MACHINERY", "VEHICLE", "TOOLS"],
        "ソフトウエアなどの無形固定資産": ["INTANGIBLE"],
    }
    names = {"定額法": "STRAIGHT_LINE", "定率法": "DECLINING_BALANCE"}
    rows = table("depreciation/methods.md", "| 資産 | 取得日")
    expected: dict[date, set[tuple[str, str]]] = {date(2016, 3, 31): set(), date(2016, 4, 1): set()}
    for asset, period, methods in rows:
        start, _, end = period.replace(" 以後", "").partition("〜")
        for day, found in expected.items():
            if date.fromisoformat(start) <= day <= date.fromisoformat(end or "9999-12-31"):
                found |= {(k, names[m]) for k in kinds[asset] for m in methods.split("、")}
    for day, pairs in expected.items():
        rule_set = BOOK.find(codes.DEPRECIATION_METHOD, AcquisitionDate(day))
        assert {(r.key1, r.key2) for r in rule_set.rows} == pairs


def test_rounding() -> None:
    rows = table("consumption-tax/calculation.md", "| 順 | 計算 | 端数")
    assert [row[2].split("。")[0] for row in rows[:5]] == [
        "千円未満切捨て",
        "1円未満切捨て",
        "1円未満切捨て",
        "百円未満切捨て",
        "百円未満切捨て",
    ]
    year = TaxYear(2026)
    assert BOOK.find(codes.CONSUMPTION_TAX_BASE_ROUNDING, year).round(4_363_636) == 4_363_000
    assert BOOK.find(codes.CONSUMPTION_TAX_AMOUNT_ROUNDING, year).round(19, 10) == 1
    assert BOOK.find(codes.CONSUMPTION_TAX_PAYMENT_ROUNDING, year).round(68_063) == 68_000
    assert BOOK.find(codes.CONSUMPTION_TAX_REFUND_ROUNDING, year).round(68_063) == 68_063
    assert BOOK.find(codes.TAXABLE_INCOME_ROUNDING, year).round(972_999) == 972_000
    assert BOOK.find(codes.INCOME_TAX_PAYMENT_ROUNDING, year).round(199) == 100


def test_every_rule_is_checked_against_docs() -> None:
    """種類を足したら、このファイルに照合を足す。"""
    source = Path(__file__).read_text(encoding="utf-8")
    names = {name for name, value in vars(codes).items() if isinstance(value, RuleCode)}
    assert {name for name in names if f"codes.{name}" not in source} == set()


def test_spouse_taxpayer_limit() -> None:
    header = "| 配偶者の合計所得金額 |"
    text = (DOCS / "income-tax/personal-deductions.md").read_text(encoding="utf-8")
    line = next(line for line in text.splitlines() if line.startswith(header))
    cells = [cell.strip() for cell in line.strip("|").split("|")][1:]
    limits = BOOK.find(codes.SPOUSE_DEDUCTION_TAXPAYER_LIMIT, TaxYear(2026))
    for key, cell in zip(("UP_TO_9M", "UP_TO_9_5M", "UP_TO_10M"), cells, strict=True):
        assert band(cell)[1] == limits.amount(key) + 1


def test_simple_bookkeeping_revenue_limit() -> None:
    rows = table("blue-return/special-deduction.md", "| 要件の組み合わせ")
    limit = BOOK.find(codes.SIMPLE_BOOKKEEPING_REVENUE_LIMIT, TaxYear(2027)).amount()
    assert [band(row[0]) for row in rows[-2:]] == [(0, limit + 1), (limit + 1, None)]
    assert BOOK.find_optional(codes.SIMPLE_BOOKKEEPING_REVENUE_LIMIT, TaxYear(2026)) is None


def test_reduced_food_deemed_purchase_ratio() -> None:
    text = (DOCS / "consumption-tax/simplified.md").read_text(encoding="utf-8")
    assert "2027-04-01 から 2029-03-31 までの税率1%の飲食料品の売上げは、売上税額と同じ額" in text
    code = codes.REDUCED_FOOD_DEEMED_PURCHASE_RATIO
    for day in (date(2027, 4, 1), date(2029, 3, 31)):
        assert exact(BOOK.find(code, TransactionDate(day)).ratio()) == 1
    for day in (date(2027, 3, 31), date(2029, 4, 1)):
        assert BOOK.find_optional(code, TransactionDate(day)) is None


def test_high_income_tax_limit() -> None:
    rows = table("income-tax/calculation.md", "| 年分 | 基準所得金額")
    for years, (_, amount) in zip(((2025, 2026), (2027, 2040)), rows, strict=True):
        for year in years:
            assert BOOK.find(codes.HIGH_INCOME_TAX_LIMIT, TaxYear(year)).amount() == yen(amount)
