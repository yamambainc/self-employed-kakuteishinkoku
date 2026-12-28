"""取引を、1 件ずつ確かめずに仕訳にしてよいかの検査。自動の確定と、まとめた仕訳で使う。"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from books.domain.statement import Direction, KindCode
from books.store import transactions as stored_transactions
from books.types.liabilities import OpenLiability
from books.types.screening import Obstacle
from books.types.transactions import Transaction
from books.types.years import FiscalYear
from books.usecase import liabilities, settlements, transactions
from books.usecase.context import Context
from books.usecase.years import list_years

TRANSFER_DAYS = 3


@dataclass(frozen=True)
class Facts:
    """たくさんの取引を調べるために、1 回だけ読むデータ。"""

    years: Mapping[int, FiscalYear]
    book: settlements.Book
    liabilities: Sequence[OpenLiability]


def read_facts(ctx: Context) -> Facts:
    return Facts(
        years={y.year: y for y in list_years(ctx).items},
        book=settlements.read_book(ctx),
        liabilities=liabilities.open_liabilities(ctx),
    )


def find_obstacles(ctx: Context, facts: Facts, found: Sequence[Transaction]) -> dict[str, Obstacle]:
    """取引の ID ごとの、1 件ずつ確かめる理由。確かめずに仕訳にしてよければ、ID も入れない。"""
    obstacles = {t.id: x for t in found if (x := _own_obstacle(facts, t))}
    rest = [t for t in found if t.id not in obstacles]
    existing = transactions.existing_entry_ids(ctx, rest)
    transfers = transfer_ids(ctx, rest)
    for t in rest:
        if t.id in existing:
            obstacles[t.id] = Obstacle(
                code="EXISTING_ENTRY",
                message="同じ動きを表す仕訳が、すでに登録されている可能性があります",
            )
        elif t.id in transfers:
            obstacles[t.id] = Obstacle(code="TRANSFER", message="口座間の移動の可能性があります")
        elif x := _unsettled_obstacle(facts, t):
            obstacles[t.id] = x
    return obstacles


def _own_obstacle(facts: Facts, transaction: Transaction) -> Obstacle | None:
    """取引の内容だけで分かる理由。"""
    if transaction.entry:
        return Obstacle(
            code="ALREADY_POSTED", message=f"仕訳 {transaction.entry.entry_no} があります"
        )
    if transaction.is_merged:
        return Obstacle(code="MERGED", message="口座間の移動としてまとめてあります")
    # 返金は、元の支払いを確かめて仕訳する。もう一度経費や売上にしない
    if transaction.is_card_refund:
        return Obstacle(code="REFUND", message="カードの支払いの取消や返金です")
    if transaction.ledger_lines[0].kind_code == KindCode.CORRECTION:
        return Obstacle(code="CORRECTION", message="金融機関の訂正の明細です")
    if message := _year_problem(facts, transaction.line_date):
        return Obstacle(code="YEAR_NOT_OPEN", message=message)
    return None


def _unsettled_obstacle(facts: Facts, transaction: Transaction) -> Obstacle | None:
    """残っている未払金や請求との関係。"""
    if payables(facts, transaction):
        return Obstacle(code="PAYABLE", message="計上済みの未払金などの支払いの可能性があります")
    if settlements.is_receipt(facts.book, transaction):
        return Obstacle(code="RECEIVABLE", message="請求への入金の可能性があります")
    if settlements.has_open_invoice(facts.book, transaction):
        return Obstacle(code="RECEIVABLE", message="請求の残っている取引先への出金です")
    return None


def _year_problem(facts: Facts, day: date) -> str | None:
    year = facts.years.get(day.year)
    if year is None:
        return f"{day.year} 年分を作成していません"
    if year.state != "OPEN":
        return f"{day.year} 年分は締めてあります"
    if day < year.book_start_date:
        return "帳簿の開始日より前の取引です"
    return None


def transfer_ids(ctx: Context, found: Sequence[Transaction]) -> dict[str, list[str]]:
    """取引の ID ごとの、別の口座の、逆向きで同じ額の、日付が近い取引。無ければ、ID も入れない。"""
    lines = {t.ledger_lines[0].id: t.id for t in found if not t.is_merged}
    others = stored_transactions.possible_transfer_ids(
        ctx.connection, [t.ledger_lines[0] for t in found if not t.is_merged], TRANSFER_DAYS
    )
    return {lines[line_id]: ids for line_id, ids in others.items()}


def payables(facts: Facts, transaction: Transaction) -> list[OpenLiability]:
    """額が一致するか、取引先が同じ、支払いの残っている計上。"""
    if transaction.direction != Direction.OUT or transaction.is_merged:
        return []
    partners = settlements.partners_of(facts.book, transaction)
    found = [
        x
        for x in facts.liabilities
        if x.entry_date <= transaction.line_date
        and (
            x.remaining_amount == transaction.amount
            or (x.partner_id in partners and x.remaining_amount > transaction.amount)
        )
    ]
    return sorted(
        found,
        key=lambda x: (x.partner_id not in partners, x.remaining_amount != transaction.amount),
    )
