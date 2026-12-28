"""帳簿を、PDF と CSV に書き出す表にする。"""

from collections import defaultdict
from collections.abc import Callable, Mapping
from datetime import date, datetime
from typing import Final, Literal

from service_platform.clock import JST
from service_platform.sheets import Cell, Column, Section, Sheet
from sqlalchemy import func, select

from books.store import schema
from books.usecase import accounts, assets, balances, journal, reports
from books.usecase.asset_treatments import TREATMENT_NAMES
from books.usecase.context import Context
from books.usecase.years import get_year

LedgerName = Literal["journal", "ledger", "receivable-ledger", "fixed-asset-register"]

DISPOSALS: Final[Mapping[str, str]] = {
    "RETIRED": "除却",
    "SOLD": "売却",
    "PRIVATE_USE": "家事への転用",
}
KINDS: Final[Mapping[str, str]] = {
    "OPENING": "期首残高",
    "NORMAL": "",
    "ADJUSTMENT": "決算",
    "REVERSAL": "反対仕訳",
}


def sheet(ctx: Context, year: int, name: LedgerName) -> Sheet:
    fiscal_year = get_year(ctx, year)
    title, columns, build, heading = _BOOKS[name]
    return Sheet(
        title=f"{year} 年分 {title}",
        columns=columns,
        sections=build(ctx, year),
        heading_title=heading,
        mark="確認用" if fiscal_year.state == "OPEN" else "",
    )


def file_name(ctx: Context, year: int, name: LedgerName, extension: str) -> str:
    mark = "_確認用" if get_year(ctx, year).state == "OPEN" else ""
    return f"{year}年分_{_BOOKS[name][0]}{mark}.{extension}"


def local_time(value: str) -> str:
    return datetime.fromisoformat(value).astimezone(JST).strftime("%Y-%m-%d %H:%M")


def _journal(ctx: Context, year: int) -> list[Section]:
    e = schema.journal_entry
    ids = (
        ctx.connection.execute(
            select(e.c.id)
            .where(e.c.year == year, e.c.state == "POSTED")
            .order_by(e.c.entry_date, e.c.entry_no)
        )
        .scalars()
        .all()
    )
    rows: list[list[Cell]] = []
    for start in range(0, len(ids), 500):
        for entry in journal.load_entries(ctx, ids[start : start + 500]):
            for line in entry.lines:
                rows.append(
                    [
                        entry.entry_no,
                        entry.entry_date.isoformat(),
                        KINDS[entry.kind],
                        line.account_name,
                        line.amount if line.side == "DEBIT" else None,
                        line.amount if line.side == "CREDIT" else None,
                        line.tax_category_name,
                        line.tax_amount,
                        line.partner_name,
                        entry.description,
                        entry.reverses.entry_no if entry.reverses else None,
                        local_time(entry.posted_at),
                    ]
                )
    return [Section("", rows)]


def _ledger(ctx: Context, year: int) -> list[Section]:
    sections = []
    for book in reports.ledgers(ctx, year):
        rows: list[list[Cell]] = [
            [None, _first_day(ctx, year), "期首残高", *[None] * 4, book.opening_amount, None, None]
        ]
        for row in book.rows:
            rows.append(
                [
                    row.entry.entry_no,
                    row.entry_date.isoformat(),
                    "、".join(row.counter_accounts),
                    row.partner_name,
                    row.description,
                    row.amount if row.side == "DEBIT" else None,
                    row.amount if row.side == "CREDIT" else None,
                    row.balance_amount,
                    row.reverses_entry_no,
                    local_time(row.posted_at),
                ]
            )
        rows.append(
            [
                None,
                None,
                "合計",
                None,
                None,
                book.debit_total,
                book.credit_total,
                book.closing_amount,
                None,
                None,
            ]
        )
        sections.append(Section(book.account_name, rows))
    return sections


def _receivable(ctx: Context, year: int) -> list[Section]:
    """取引先ごとの売掛金。売掛金の科目の、すべての仕訳行から作る。"""
    x, p, v = schema.posted_line, schema.partner, schema.invoice
    s, a, r = schema.settlement, schema.settlement_allocation, schema.journal_entry.alias()
    c = ctx.connection
    account = accounts.role_account(ctx, "RECEIVABLE").code
    names = {r.id: r.name for r in c.execute(select(p.c.id, p.c.name).order_by(p.c.name, p.c.id))}
    opening: dict[str | None, int] = defaultdict(int)
    # 帳簿の開始日より前から残る請求は、開始仕訳の売掛金の内訳になる
    for row in c.execute(
        select(v.c.partner_id, func.sum(v.c.total_amount))
        .where(v.c.journal_entry_id.is_(None), v.c.voided_at.is_(None))
        .group_by(v.c.partner_id)
    ):
        opening[row[0]] += row[1]
    for row in c.execute(
        select(x.c.partner_id, func.sum(x.c.signed_amount))
        .where(x.c.account_code == account, x.c.year < year, x.c.partner_id.is_not(None))
        .group_by(x.c.partner_id)
    ):
        opening[row[0]] += row[1]
    whole = balances.openings(ctx)[year].get(account, 0)
    opening[None] = whole - sum(opening.values())

    numbers: dict[tuple[str, str], list[str]] = defaultdict(list)
    kinds: dict[str, str] = {}
    for entry_id, partner_id, number in c.execute(
        select(v.c.journal_entry_id, v.c.partner_id, v.c.invoice_no).where(
            v.c.journal_entry_id.is_not(None)
        )
    ):
        kinds[entry_id] = "請求"
        numbers[entry_id, partner_id].append(number)
    for entry_id, partner_id, number in c.execute(
        select(s.c.journal_entry_id, v.c.partner_id, v.c.invoice_no)
        .join(a, a.c.settlement_id == s.c.id)
        .join(v, v.c.id == a.c.invoice_id)
        .order_by(v.c.accrual_date, v.c.id)
    ):
        kinds[entry_id] = "消込"
        numbers[entry_id, partner_id].append(number)

    rows: dict[str | None, list[list[Cell]]] = defaultdict(list)
    current = dict(opening)
    for row in c.execute(
        select(x, r.c.entry_no.label("reverses_entry_no"))
        .outerjoin(r, r.c.id == x.c.reverses_entry_id)
        .where(x.c.account_code == account, x.c.year == year, x.c.base_kind != "OPENING")
        .order_by(x.c.entry_date, x.c.entry_no, x.c.line_no)
    ):
        key = row.partner_id
        current[key] = current.get(key, 0) + row.signed_amount
        source = row.reverses_entry_id or row.entry_id
        rows[key].append(
            [
                row.entry_no,
                row.entry_date,
                "、".join(filter(None, numbers.get((source, key), []))),
                "反対仕訳" if row.reverses_entry_id else kinds.get(row.entry_id, ""),
                row.description,
                row.amount if row.side == "DEBIT" else None,
                row.amount if row.side == "CREDIT" else None,
                current[key],
                row.reverses_entry_no,
                local_time(row.posted_at),
            ]
        )
    first = _first_day(ctx, year)
    return [
        Section(
            names[key] if key else "取引先なし",
            [
                [None, first, "", "期首残高", "", None, None, opening.get(key, 0), None, None],
                *rows[key],
            ],
        )
        for key in (*names, None)
        if opening.get(key) or rows[key]
    ]


def _assets(ctx: Context, year: int) -> list[Section]:
    """資産ごとの、取得からその年分までの、計上済みの償却。"""
    sections = []
    for asset in assets.list_assets(ctx).items:
        if asset.service_started_on.year > year and asset.acquired_on.year > year:
            continue
        cost = asset.acquisition_amount
        disposal = asset.disposal
        start = asset.opening_book_amount
        if start is None:
            start = cost - asset.private_use_reduction_amount
        life = f"{asset.useful_life_years} 年" if asset.useful_life_years else None
        rows: list[list[Cell]] = [
            [
                asset.service_started_on.isoformat(),
                "期首から引き継ぎ" if asset.opening_year else "使用の開始",
                TREATMENT_NAMES[asset.treatment],
                life,
                cost,
                None,
                None,
                None,
                start,
                asset.acquisition_entry.entry_no if asset.acquisition_entry else None,
            ]
        ]
        for h in asset.history:
            if h.year > year:
                continue
            rows.append(
                [
                    f"{h.year} 年分",
                    f"償却 {h.months} か月",
                    None,
                    None,
                    None,
                    h.depreciation_amount,
                    f"{h.business_num}/{h.business_den}",
                    h.expense_amount,
                    h.closing_book_amount,
                    h.entry.entry_no if h.entry else None,
                ]
            )
        if disposal and disposal.disposed_on.year <= year:
            rows.append(
                [
                    disposal.disposed_on.isoformat(),
                    DISPOSALS[disposal.kind],
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    # 一括償却資産は、手放した後も償却を続ける
                    None if asset.treatment == "LUMP_SUM_3Y" else 0,
                    disposal.entries[0].entry_no if disposal.entries else None,
                ]
            )
        sections.append(
            Section(f"{asset.name}（{asset.account_name}、数量 {asset.quantity}）", rows)
        )
    return sections


def _first_day(ctx: Context, year: int) -> str:
    start: date = get_year(ctx, year).book_start_date
    return start.isoformat()


_ENTRY = Column("仕訳番号", 6)
_DAY = Column("取引日", 9)
_REVERSES = Column("打ち消した仕訳", 6)
_POSTED = Column("入力日時", 12)

_BOOKS: Final[
    Mapping[str, tuple[str, tuple[Column, ...], Callable[[Context, int], list[Section]], str]]
] = {
    "journal": (
        "仕訳帳",
        (
            _ENTRY,
            _DAY,
            Column("種類", 7),
            Column("科目", 14),
            Column("借方", 10, is_amount=True),
            Column("貸方", 10, is_amount=True),
            Column("税区分", 12),
            Column("うち消費税", 8, is_amount=True),
            Column("取引先", 14),
            Column("摘要", 20),
            _REVERSES,
            _POSTED,
        ),
        _journal,
        "",
    ),
    "ledger": (
        "総勘定元帳",
        (
            _ENTRY,
            _DAY,
            Column("相手科目", 18),
            Column("取引先", 15),
            Column("摘要", 22),
            Column("借方", 10, is_amount=True),
            Column("貸方", 10, is_amount=True),
            Column("残高", 11, is_amount=True),
            _REVERSES,
            _POSTED,
        ),
        _ledger,
        "科目",
    ),
    "receivable-ledger": (
        "売掛帳",
        (
            _ENTRY,
            _DAY,
            Column("請求の番号", 14),
            Column("種類", 8),
            Column("摘要", 24),
            Column("請求", 10, is_amount=True),
            Column("消込", 10, is_amount=True),
            Column("残高", 11, is_amount=True),
            _REVERSES,
            _POSTED,
        ),
        _receivable,
        "取引先",
    ),
    "fixed-asset-register": (
        "固定資産台帳",
        (
            Column("日付、年分", 10),
            Column("内容", 12),
            Column("処理", 14),
            Column("耐用年数", 7),
            Column("取得価額", 10, is_amount=True),
            Column("償却費", 10, is_amount=True),
            Column("事業の割合", 8),
            Column("必要経費", 10, is_amount=True),
            Column("未償却残高", 10, is_amount=True),
            _ENTRY,
        ),
        _assets,
        "資産",
    ),
}
