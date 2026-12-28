"""消込で、手数料と貸倒れを、請求の売上の行に割り振る。税区分は、売上のものに合わせる。"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Final

from books.domain.chart import PURCHASE_OUT

# 貸倒れの行に付けられる税区分
BAD_DEBT_CATEGORIES: Final = frozenset(
    {
        "bad_debt_taxable_standard",
        "bad_debt_taxable_reduced_food",
        "bad_debt_taxable_reduced_news",
        PURCHASE_OUT,
    }
)
_TAXABLE_SALE = "sale_taxable_"


@dataclass(frozen=True)
class SalePart:
    """売上の 1 行か、その行に割り振った額。"""

    account_code: str
    tax_category_code: str
    amount: int

    @property
    def is_taxable(self) -> bool:
        return self.tax_category_code.startswith(_TAXABLE_SALE)


def split(sales: Sequence[SalePart], amount: int) -> list[SalePart]:
    """売上の行の額の割合で分ける。端数は、最後の行に入れる。0 円の行は返さない。"""
    total = sum(x.amount for x in sales)
    parts = [amount * x.amount // total for x in sales[:-1]]
    parts.append(amount - sum(parts))
    return [replace(x, amount=part) for x, part in zip(sales, parts, strict=True) if part]


def discount_category(sale: SalePart) -> str:
    """売上の値引きにするときの税区分。課税売上では、売上の返還にする。"""
    if not sale.is_taxable:
        return sale.tax_category_code
    return "sale_return_taxable_" + sale.tax_category_code.removeprefix(_TAXABLE_SALE)


def bad_debts(sales: Sequence[SalePart], amount: int) -> dict[str, int]:
    """貸倒れの税区分ごとの額。"""
    parts: dict[str, int] = defaultdict(int)
    for x in split(sales, amount):
        parts[_bad_debt_category(x)] += x.amount
    return dict(parts)


def _bad_debt_category(sale: SalePart) -> str:
    """売上の税区分に対応する、貸倒れの税区分。課税売上でなければ、不課税とする。"""
    if not sale.is_taxable:
        return PURCHASE_OUT
    return "bad_debt_taxable_" + sale.tax_category_code.removeprefix(_TAXABLE_SALE)


def is_taxable_bad_debt(category: str) -> bool:
    return category.startswith("bad_debt_")
