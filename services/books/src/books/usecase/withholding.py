"""入金の額が、源泉徴収された後の報酬の額になりうるか。"""

from taxrules import PaymentDate, codes

from books.domain.withholding import find_bill
from books.store.tax import DatabaseRules
from books.types.transactions import Transaction
from books.types.withholding import WithholdingGuess
from books.usecase.context import Context
from books.usecase.tax_rates import consumption_rate


def guess_withholding(ctx: Context, transaction: Transaction) -> WithholdingGuess | None:
    if (
        transaction.direction != "IN"
        or transaction.is_card_refund
        or transaction.is_merged
        or not transaction.counterparty
    ):
        return None
    day = transaction.line_date
    rule = DatabaseRules(ctx.connection).find_optional(codes.WITHHOLDING_TAX, PaymentDate(day))
    if rule is None:
        return None
    found = find_bill(transaction.amount, consumption_rate(ctx, day, "STANDARD").ratio, rule)
    if found is None:
        return None
    return WithholdingGuess(total_amount=found.total, withholding_amount=found.withheld)
