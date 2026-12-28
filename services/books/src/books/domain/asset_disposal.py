"""固定資産を手放したときの仕訳。帳簿価額、代金、譲渡費用を、事業の分と家事の分に分ける。"""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Final, Literal

from arithmetic import Ratio

from books.domain.apportionment import business_part
from books.domain.chart import STANDARD
from books.domain.depreciation import retirement_loss

Kind = Literal["RETIRED", "SOLD", "PRIVATE_USE"]

# 売却の額が、譲渡所得でなく、事業所得の収入になる処理
BUSINESS_INCOME_TREATMENTS: Final = frozenset({"EXPENSE", "LUMP_SUM_3Y"})


@dataclass(frozen=True)
class Line:
    side: Literal["DEBIT", "CREDIT"]
    account_code: str
    amount: int
    tax_category_code: str | None = None


@dataclass(frozen=True)
class Entry:
    title: str
    lines: tuple[Line, ...]


@dataclass(frozen=True)
class Accounts:
    """仕訳に使う科目。"""

    asset: str
    # 代金を受け取り、費用を払った科目。どちらも無ければ空
    cash: str
    owner_draw: str
    owner_contribution: str


@dataclass(frozen=True)
class Disposal:
    kind: Kind
    treatment: str
    # 手放した日までの償却をした後の、帳簿価額
    book: int
    # 手放した日の、事業で使う割合
    ratio: Ratio
    # 売却の額。除却では廃材などを売った額、家事への転用では時価
    proceeds: int
    insurance: int
    expense: int
    # 売却の額の、事業の分の税区分
    tax_category_code: str

    @property
    def removed(self) -> int:
        """帳簿から除く額。一括償却資産は、手放しても帳簿に残し、3 年目まで償却する。"""
        return 0 if self.treatment == "LUMP_SUM_3Y" else self.book

    @property
    def taxable_proceeds(self) -> int:
        """売却の額のうち、消費税の売上になる事業の分。"""
        return business_part(self.proceeds, self.ratio)


def entries(x: Disposal, accounts: Accounts, *, proceeds_tax: int = 0) -> list[Entry]:
    """帳簿価額を除く仕訳、代金の仕訳、譲渡費用の仕訳。0 円の行と、行の無い仕訳は作らない。

    proceeds_tax は、廃材を売った額のうち、税抜経理で仮受消費税に分ける額。
    """
    match x.kind:
        case "RETIRED":
            found = _retired(x, accounts, proceeds_tax)
        case "SOLD":
            found = _sold(x, accounts)
        case "PRIVATE_USE":
            found = _moved(x, accounts)
    kept = (Entry(e.title, tuple(n for n in e.lines if n.amount)) for e in found)
    return [e for e in kept if e.lines]


def _retired(x: Disposal, a: Accounts, tax: int) -> Iterator[Entry]:
    recovered = x.proceeds + x.insurance
    # 税抜経理では、廃材の代金に含まれる消費税は、資産の回収にならない
    loss = retirement_loss(x.removed, recovered - tax, x.ratio)
    scrap = x.taxable_proceeds
    yield Entry(
        "除却",
        (
            Line("DEBIT", a.cash, recovered),
            Line("DEBIT", "asset_retirement_loss", loss.expense),
            Line("DEBIT", a.owner_draw, loss.private_amount),
            # 廃材を売った額は、消費税の売上として集計する
            Line("CREDIT", a.asset, scrap, x.tax_category_code),
            Line("CREDIT", a.asset, x.removed - (scrap - tax)),
        ),
    )


def _sold(x: Disposal, a: Accounts) -> Iterator[Entry]:
    yield _removal("売却した資産の帳簿価額", x, a)
    is_business = x.treatment in BUSINESS_INCOME_TREATMENTS
    income, cost = ("other_income", "fees") if is_business else (a.owner_contribution, a.owner_draw)
    business = x.taxable_proceeds
    # 売却の額を消費税の売上として集計できるように、差額だけの行にしない
    yield Entry(
        "売却",
        (
            Line("DEBIT", a.cash, x.proceeds),
            Line("CREDIT", income, business, x.tax_category_code),
            Line("CREDIT", a.owner_contribution, x.proceeds - business),
        ),
    )
    business = business_part(x.expense, x.ratio)
    yield Entry(
        "売却の費用",
        (
            Line("DEBIT", cost, business, STANDARD),
            Line("DEBIT", a.owner_draw, x.expense - business),
            Line("CREDIT", a.cash, x.expense),
        ),
    )


def _moved(x: Disposal, a: Accounts) -> Iterator[Entry]:
    yield _removal("家事への転用", x, a)
    # 消費税では、時価で譲渡したものとみなす。所得には影響しない
    business = x.taxable_proceeds
    yield Entry(
        "家事への転用の時価",
        (
            Line("DEBIT", a.owner_draw, business),
            Line("CREDIT", a.owner_contribution, business, x.tax_category_code),
        ),
    )


def _removal(title: str, x: Disposal, a: Accounts) -> Entry:
    return Entry(
        title, (Line("DEBIT", a.owner_draw, x.removed), Line("CREDIT", a.asset, x.removed))
    )
