"""入金の額が、源泉徴収された後の報酬の額になりうるか。"""

from dataclasses import dataclass

from arithmetic import Ratio, Rounding, divide
from service_platform.api import Output
from taxrules import PaymentDate, RuleSet, codes

from books.store.tax import DatabaseRules
from books.usecase import transactions
from books.usecase.context import Context
from books.usecase.tax_rates import consumption_rate

# 報酬の額は、この単位の額とみなす。偶然に一致する入金を減らすため
UNIT = 1000


class WithholdingGuess(Output):
    """請求の額と、引かれたと思われる源泉徴収税額。"""

    total_amount: int
    withholding_amount: int


@dataclass(frozen=True)
class _Form:
    """報酬の額から、請求の額と、源泉徴収の対象の額を求める式。"""

    is_taxed: bool
    # 請求書で消費税を分けていれば、税抜の額から引く
    is_withheld_from_total: bool

    def total(self, fee: int, rate: Ratio) -> int:
        return fee + (divide(fee * rate.num, rate.den, Rounding.FLOOR) if self.is_taxed else 0)

    def withheld(self, fee: int, rate: Ratio, rule: RuleSet) -> int:
        return rule.calculate(self.total(fee, rate) if self.is_withheld_from_total else fee)


_FORMS = (_Form(True, False), _Form(True, True), _Form(False, False))


def guess_withholding(
    ctx: Context, transaction: transactions.Transaction
) -> WithholdingGuess | None:
    if (
        transaction.direction != "IN"
        or transaction.is_card_refund
        or transaction.is_merged
        or not transaction.counterparty
    ):
        return None
    day, received = transaction.line_date, transaction.amount
    rule = DatabaseRules(ctx.connection).find_optional(codes.WITHHOLDING_TAX, PaymentDate(day))
    if rule is None:
        return None
    rate = consumption_rate(ctx, day, "STANDARD").ratio
    for form in _FORMS:
        # 手取りは、報酬が増えると増える。手取りが入金の額になる、UNIT の倍数の報酬を探す
        low, high = 1, received * 2 // UNIT + 2
        while low < high:
            middle = (low + high) // 2 * UNIT
            if form.total(middle, rate) - form.withheld(middle, rate, rule) < received:
                low = middle // UNIT + 1
            else:
                high = middle // UNIT
        total = form.total(low * UNIT, rate)
        withheld = form.withheld(low * UNIT, rate, rule)
        if total - withheld == received:
            return WithholdingGuess(total_amount=total, withholding_amount=withheld)
    return None
