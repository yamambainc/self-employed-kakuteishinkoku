"""残高の型。金額は、借方を正、貸方を負とする。"""

from dataclasses import dataclass

from closing_contract import Category


@dataclass(frozen=True)
class AccountInfo:
    code: str
    name: str
    category: Category
    report_line: str

    @property
    def sign(self) -> int:
        """残高が、ふつう借方に出る科目は 1、貸方に出る科目は -1。"""
        if self.report_line == "CLOSING_INVENTORY":
            return -1
        is_debit = self.category in ("ASSET", "EXPENSE") or self.report_line == "OWNER_DRAW"
        return 1 if is_debit else -1


@dataclass(frozen=True)
class Movement:
    """1 か月の、1 つの科目の動き。"""

    year: int
    month: int
    account: str
    is_adjustment: bool
    amount: int
