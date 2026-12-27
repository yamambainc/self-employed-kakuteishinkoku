"""多数の入力で、いつも成り立つ性質を確かめる。"""

import json
from dataclasses import replace
from datetime import date

from filing.domain.income_tax import (
    Casualty,
    Closing,
    CreditKind,
    ElectronicBooks,
    FamilyMember,
    IncomeKind,
    LossCarryover,
    LossKind,
    OtherIncome,
    Payments,
    PremiumKind,
    Relation,
    ReturnInput,
    ReturnType,
    Taxpayer,
    calculate,
    canonical_json,
)
from hypothesis import given
from hypothesis import strategies as st
from taxrules import RuleBook, read_rules

BOOK = RuleBook(read_rules())
money = st.integers(0, 9_000_000)
NO_EXPENSE = {IncomeKind.SALARY, IncomeKind.PUBLIC_PENSION, IncomeKind.INTEREST}


@st.composite
def others(draw: st.DrawFn) -> OtherIncome:
    kind = draw(st.sampled_from(IncomeKind))
    return OtherIncome(
        kind,
        draw(money),
        0 if kind in NO_EXPENSE else draw(money),
        withheld=draw(st.integers(0, 500_000)),
        credit=draw(st.sampled_from(CreditKind)),
        land_loan_interest=draw(st.integers(0, 1_000_000)),
        through_broker=draw(st.booleans()),
    )


@st.composite
def returns(draw: st.DrawFn) -> ReturnInput:
    year = draw(st.integers(2025, 2030))
    return_type = draw(st.sampled_from(ReturnType))
    keys = draw(
        st.lists(
            st.tuples(st.integers(year - 5, year - 1), st.sampled_from(LossKind)),
            unique=True,
            max_size=6,
        )
    )
    return ReturnInput(
        year=year,
        closing=Closing(
            return_type,
            draw(money),
            draw(st.integers(-9_000_000, 9_000_000)),
            withheld=draw(money),
        ),
        taxpayer=Taxpayer(draw(st.dates(date(1940, 1, 1), date(2005, 12, 31)))),
        electronic_books=draw(st.sampled_from(ElectronicBooks)),
        other_incomes=tuple(draw(st.lists(others(), max_size=6))),
        carryovers=tuple(
            LossCarryover(origin, kind, ReturnType.BLUE, draw(money)) for origin, kind in keys
        ),
        family=tuple(
            draw(
                st.lists(
                    st.builds(
                        FamilyMember,
                        st.sampled_from([Relation.PARENT, Relation.OTHER]),
                        st.dates(date(1930, 1, 1), date(2024, 12, 31)),
                        income=st.integers(0, 2_000_000),
                    ),
                    max_size=3,
                )
            )
        ),
        payments=Payments(
            premiums=draw(st.dictionaries(st.sampled_from(PremiumKind), money)),
            casualty=draw(st.none() | st.builds(Casualty, money, money, money)),
        ),
        prepaid=draw(money),
    )


@given(returns())
def test_every_return_passes_the_checks(data: ReturnInput) -> None:
    result = calculate(data, BOOK)
    assert result.problems == ()
    settlement = result.settlement
    assert min(settlement.payable, settlement.refundable) == 0
    assert settlement.payable % 100 == 0
    assert result.tax.taxable % 1000 == 0
    assert result.tax.total >= 0
    assert not (result.uses_loss_form and result.uses_separate_form)


@given(returns())
def test_same_input_gives_same_result(data: ReturnInput) -> None:
    assert calculate(data, BOOK) == calculate(data, BOOK)


@given(returns())
def test_order_of_input_does_not_matter(data: ReturnInput) -> None:
    turned = replace(
        data,
        other_incomes=data.other_incomes[::-1],
        carryovers=data.carryovers[::-1],
        family=data.family[::-1],
    )
    first, second = calculate(data, BOOK), calculate(turned, BOOK)
    assert first.tax == second.tax
    assert first.settlement == second.settlement
    assert set(first.after_carryover.uses) == set(second.after_carryover.uses)


@given(returns(), st.integers(1, 3_000_000))
def test_more_social_insurance_never_raises_tax(data: ReturnInput, extra: int) -> None:
    premiums = dict(data.payments.premiums)
    premiums[PremiumKind.SOCIAL_INSURANCE] = premiums.get(PremiumKind.SOCIAL_INSURANCE, 0) + extra
    more = replace(data, payments=replace(data.payments, premiums=premiums))
    assert calculate(more, BOOK).tax.calculated <= calculate(data, BOOK).tax.calculated


@given(returns())
def test_losses_are_neither_created_nor_lost(data: ReturnInput) -> None:
    """期限内の損失は、使った額と残りの合計が、もとの額になる。最後の年だけ残りが消える。"""
    for use in calculate(data, BOOK).after_carryover.uses:
        age = data.year - use.source.origin_year
        if age < 3:
            assert use.used + use.remaining == use.source.amount
        else:
            assert use.remaining == 0
        assert use.expired == (age > 3)


@given(returns())
def test_last_step_of_each_target_is_the_value(data: ReturnInput) -> None:
    """金額から根拠をたどれるように、段階の名前が結果の項目を指す。"""
    result = calculate(data, BOOK)
    values = json.loads(canonical_json(result))
    last = {step.target: step.result for step in result.steps}
    for target, amount in last.items():
        found = values
        for name in target.split("."):
            found = found[int(name) if name.isdigit() else name]
        assert found == amount, target
