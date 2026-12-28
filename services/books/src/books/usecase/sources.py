"""取込元と、取り込んだ明細。"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Literal, Self

from pydantic import ConfigDict, Field, model_validator
from service_platform import paging
from service_platform.api import Input, Output
from service_platform.clock import now_utc, today_jst
from service_platform.ids import new_id
from service_platform.problems import conflict, not_found, unprocessable
from sqlalchemy import ColumnElement, Row, and_, exists, func, or_, select

from books.domain.coverage import (
    Coverage,
    balance_after,
    before_first,
    bridged,
    disconnected,
    missing_periods,
    outside,
)
from books.domain.names import normalize
from books.domain.statement import Direction, KindCode
from books.store import schema
from books.types.values import MAX_AMOUNT
from books.usecase import accounts
from books.usecase.context import Context
from books.usecase.years import first_book_day

Nature = Literal["LEDGER", "DETAIL"]
# 承認番号による結び付けを残す主体
AUTO_LINK_ACTOR = "system:approval"


class ImportSourceInput(Input):
    name: str = Field(min_length=1, max_length=60)
    nature: Nature
    ledger_account_code: str | None = None
    parent_source_id: str | None = None
    # クレジットカードだけで指定する。省くと、最初の年分の帳簿の開始日にする
    booking_started_on: date | None = Field(default=None, strict=False)
    opened_on: date | None = Field(default=None, strict=False)
    closed_on: date | None = Field(default=None, strict=False)
    # 取込の応答の detected に入る値
    external_account_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    account_label: str | None = Field(default=None, max_length=3)

    @model_validator(mode="after")
    def _matches_nature(self) -> Self:
        if self.nature == "LEDGER":
            if not self.ledger_account_code:
                raise ValueError("口座やカードには、残高を持つ科目が要ります")
            if self.parent_source_id:
                raise ValueError("口座やカードには、親の取込元を指定できません")
        elif not self.parent_source_id or self.ledger_account_code or self.booking_started_on:
            raise ValueError("利用明細には、実際にお金が動く取込元だけを指定してください")
        return self


class ImportSourcePatch(Input):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    opened_on: date | None = Field(default=None, strict=False)
    closed_on: date | None = Field(default=None, strict=False)
    # クレジットカードだけで変えられる。取り込んだ後は、早める方向だけに変えられる
    booking_started_on: date | None = Field(default=None, strict=False)


class Period(Output):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    start: date = Field(alias="from")
    end: date = Field(alias="to")


class ImportSource(Output):
    id: str
    name: str
    nature: Nature
    ledger_account_code: str | None
    ledger_account_name: str | None
    parent_source_id: str | None
    booking_started_on: date | None
    opened_on: date | None
    closed_on: date | None
    account_label: str | None
    has_imports: bool
    # 取引を作り始める日より前で、取引を作っていない明細
    before_booking_count: int
    # 取引を作り始める日以後で、取引になっていない明細。いつも 0 になる
    unbooked_count: int
    # 先月末までの、明細の無い期間
    missing_periods: list[Period]


class ImportSourceList(Output):
    items: list[ImportSource]


def periods(found: list[Any]) -> list[Period]:
    return [Period(start=p.start, end=p.end) for p in found]


def coverages(ctx: Context, source_id: str) -> list[Coverage]:
    f = schema.import_file
    rows = ctx.connection.execute(select(f).where(f.c.source_id == source_id))
    return [
        Coverage(
            date.fromisoformat(r.period_from),
            date.fromisoformat(r.period_to),
            date.fromisoformat(r.exported_on),
            r.opening_amount,
            r.closing_amount,
        )
        for r in rows
    ]


def _connected(ctx: Context, row: Row[Any]) -> list[Coverage]:
    """取り込んだ期間と、残高のつながりから、明細が無かったと分かる期間。"""
    found = coverages(ctx, row.id)
    if not found or row.booking_started_on is None:
        return found
    start = max(row.booking_started_on, row.opened_on or "")
    is_from_books = row.booking_started_on == first_book_day(ctx).isoformat()
    before = (
        before_first(found, date.fromisoformat(start), _opening_amount(ctx, row))
        # 帳簿の途中から取引を作るカードでは、期首残高と比べられない
        if is_from_books
        else []
    )
    return [*bridged(found), *before]


def _opening_amount(ctx: Context, row: Row[Any]) -> int:
    """期首残高の、口座の科目の額。借方を正とする。"""
    x = schema.posted_line
    total = ctx.connection.execute(
        select(func.coalesce(func.sum(x.c.signed_amount), 0)).where(
            x.c.account_code == row.ledger_account_code, x.c.base_kind == "OPENING"
        )
    ).scalar_one()
    return int(total)


def _confirmations(ctx: Context, source_id: str) -> list[Coverage]:
    k = schema.source_balance_confirmation
    return [
        Coverage(
            date.fromisoformat(r.covered_from),
            date.fromisoformat(r.as_of),
            date.fromisoformat(r.as_of) + timedelta(days=1),
            None,
        )
        for r in ctx.connection.execute(select(k).where(k.c.source_id == source_id))
    ]


def _confirmed(ctx: Context, source_id: str) -> list[Coverage]:
    """残高の確認は、その期間の明細をすべて取り込んだことの確認も兼ねる。

    確かめた後に取り込んだ明細で、前後の残高が違うと分かった間には使わない。
    """
    broken = disconnected(coverages(ctx, source_id))
    return [part for x in _confirmations(ctx, source_id) for part in outside(x, broken)]


def list_sources(ctx: Context) -> ImportSourceList:
    s, a = schema.import_source, schema.account
    rows = ctx.connection.execute(
        select(s, a.c.name.label("ledger_account_name"))
        .outerjoin(a, a.c.code == s.c.ledger_account_code)
        .order_by(s.c.nature.desc(), s.c.name)
    ).all()
    return ImportSourceList(items=[_source(ctx, r) for r in rows])


def _source(ctx: Context, row: Row[Any]) -> ImportSource:
    found = coverages(ctx, row.id)
    starts = [date.fromisoformat(d) for d in (row.booking_started_on, row.opened_on) if d]
    end = today_jst().replace(day=1) - timedelta(days=1)
    if row.closed_on:
        end = min(end, date.fromisoformat(row.closed_on))
    # 利用明細は残高を動かさず、期間の抜けを確かめる必要が無い
    missing = (
        missing_periods(
            [*_connected(ctx, row), *_confirmed(ctx, row.id)], max(starts, default=None), end
        )
        if found and row.nature == "LEDGER"
        else []
    )
    computed = {"has_imports", "missing_periods", "before_booking_count", "unbooked_count"}
    names = set(ImportSource.model_fields) - computed
    return ImportSource(
        **{n: row._mapping[n] for n in names},
        has_imports=bool(found),
        before_booking_count=_before_booking(ctx, row),
        unbooked_count=len(unbooked_lines(ctx, row.id)),
        missing_periods=periods(missing),
    )


class StatementGap(Output):
    """年分の中の、明細の無い期間。前後の残高がつながる期間は含まない。"""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    source_id: str
    source_name: str
    start: date = Field(alias="from")
    end: date = Field(alias="to")
    message: str
    # 取引が無かったと確かめるときに、残高の確認に送る額。確かめられない期間では空
    confirm_amount: int | None
    # 残高の確認で補えるか。前後の残高が違う期間は、明細を取り込むしかない
    can_confirm: bool


class StatementGapList(Output):
    items: list[StatementGap]


@dataclass(frozen=True)
class YearEnd:
    """年分の終わりの、明細のそろい方と残高。残高は、借方を正とする。"""

    source_id: str
    name: str
    account_code: str
    # 残高を比べる日
    day: date
    gaps: list[StatementGap]
    # 明細の残高か、利用者が確かめた残高。どちらも無ければ空
    statement_amount: int | None


def year_ends(ctx: Context, year: int, signs: Mapping[str, int]) -> list[YearEnd]:
    """口座とカードごとの、年分の終わりの状態。signs は、科目の残高がふつう出る側。"""
    s, x, k = schema.import_source, schema.source_line, schema.source_balance_confirmation
    c = ctx.connection
    found = []
    for row in c.execute(select(s).where(s.c.nature == "LEDGER").order_by(s.c.name)).all():
        start = max(
            date(year, 1, 1),
            date.fromisoformat(row.booking_started_on),
            date.fromisoformat(row.opened_on or "0001-01-01"),
        )
        end = min(date(year, 12, 31), date.fromisoformat(row.closed_on or "9999-12-31"))
        if start > end:
            continue
        covered = _connected(ctx, row)
        totals = {
            date.fromisoformat(r.line_date): r.total
            for r in c.execute(
                select(
                    x.c.line_date,
                    func.sum(func.iif(x.c.direction == "IN", x.c.amount, -x.c.amount)).label(
                        "total"
                    ),
                )
                .where(x.c.source_id == row.id, x.c.state == "CONFIRMED")
                .group_by(x.c.line_date)
            )
        }
        amount = balance_after(end, covered, totals)
        if amount is None:
            confirmed = c.execute(
                select(k.c.amount)
                .where(k.c.source_id == row.id, k.c.as_of == end.isoformat())
                .order_by(k.c.confirmed_at.desc(), k.c.id.desc())
                .limit(1)
            ).scalar()
            if confirmed is not None:
                amount = confirmed * signs[row.ledger_account_code]
        found.append(
            YearEnd(
                source_id=row.id,
                name=row.name,
                account_code=row.ledger_account_code,
                day=end,
                gaps=[
                    _gap(ctx, row, p, covered, signs[row.ledger_account_code])
                    for p in missing_periods([*covered, *_confirmed(ctx, row.id)], start, end)
                ],
                statement_amount=amount,
            )
        )
    return found


def _gap(
    ctx: Context,
    row: Row[Any],
    period: tuple[date, date],
    covered: Sequence[Coverage],
    sign: int,
) -> StatementGap:
    """足りない期間の、直し方。前後の残高が分かれば添える。"""
    start, end = period
    confirmations = _confirmations(ctx, row.id)
    after = next(
        (c.opening_amount for c in covered if c.period_from == end + timedelta(days=1)), None
    )
    has_later = any(c.period_from > end for c in covered)
    confirm = None
    can_confirm = True
    if not covered:
        message = "明細のファイルを取り込んでください"
    elif not has_later:
        message = "この後の明細がありません。明細を取り込むか、残高を確かめてください"
        # 最後のファイルは、最後の日の途中までの内容のことがある。その日の明細も含む残高を使う
        last = max(covered, key=lambda c: c.period_to).closing_amount
        if last is not None:
            confirm = last * sign
            message = (
                "この後の明細がありません。取引があったなら、明細を取り込んでください。"
                "無かったなら、そのことを確かめてください"
            )
    elif not any(c.period_from < start for c in covered):
        message = "明細のファイルを取り込んでください"
        if after is not None:
            opening = _opening_amount(ctx, row)
            message = (
                f"期首残高は {opening * sign:,} 円、最初の明細の前の残高は {after * sign:,} 円で、"
                "違います。この期間の明細を取り込むか、期首残高を直してください"
            )
    else:
        message = "この期間の明細を取り込んでください"
        # 抜けた間は年をまたぐことがあるので、年分で区切る前の、前後のファイルの残高を比べる
        before = max((c for c in covered if c.period_from < start), key=lambda c: c.period_to)
        later = min((c for c in covered if c.period_from > end), key=lambda c: c.period_from)
        closing, reopened = before.closing_amount, later.opening_amount
        if closing is not None and reopened is not None and closing != reopened:
            can_confirm = False
            message = (
                f"前の残高 {closing * sign:,} 円と、{later.period_from} からの明細の前の残高 "
                f"{reopened * sign:,} 円が違います。" + message
            )
            if any(c.period_from <= end and start <= c.period_to for c in confirmations):
                message = "残高を確かめた期間ですが、" + message
    return StatementGap(
        source_id=row.id,
        source_name=row.name,
        start=start,
        end=end,
        message=message,
        confirm_amount=confirm,
        can_confirm=can_confirm,
    )


class BalanceConfirmationInput(Input):
    """残高を持たない形式の取込元の、利用者が確かめた残高。"""

    covered_from: date = Field(strict=False)
    as_of: date = Field(strict=False)
    # カードでは、まだ引き落とされていない額
    amount: int = Field(ge=-MAX_AMOUNT, le=MAX_AMOUNT)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.covered_from > self.as_of:
            raise ValueError("期間の終わりが、始まりより前です")
        return self


class BalanceConfirmation(BalanceConfirmationInput):
    id: str
    confirmed_at: str


class BalanceConfirmationList(Output):
    items: list[BalanceConfirmation]


def list_balances(ctx: Context, source_id: str) -> BalanceConfirmationList:
    get_source(ctx, source_id)
    k = schema.source_balance_confirmation
    rows = ctx.connection.execute(
        select(k).where(k.c.source_id == source_id).order_by(k.c.as_of.desc(), k.c.id.desc())
    )
    return BalanceConfirmationList(
        items=[
            BalanceConfirmation(
                id=r.id,
                covered_from=r.covered_from,
                as_of=r.as_of,
                amount=r.amount,
                confirmed_at=r.confirmed_at,
            )
            for r in rows
        ]
    )


def confirm_balance(
    ctx: Context, source_id: str, data: BalanceConfirmationInput
) -> BalanceConfirmationList:
    if get_source(ctx, source_id).nature != "LEDGER":
        raise unprocessable("invalid_import_source", "残高のある口座やカードではありません")
    ctx.connection.execute(
        schema.source_balance_confirmation.insert().values(
            id=new_id(),
            source_id=source_id,
            confirmed_at=now_utc(),
            actor=ctx.actor,
            **data.model_dump(mode="json"),
        )
    )
    return list_balances(ctx, source_id)


def _before_booking(ctx: Context, row: Row[Any]) -> int:
    if row.nature != "LEDGER":
        return 0
    x = schema.source_line
    return ctx.connection.execute(
        select(func.count()).where(x.c.source_id == row.id, x.c.line_date < row.booking_started_on)
    ).scalar_one()


def _booking_start(ctx: Context, account_category: str, chosen: date | None) -> date:
    """取引を作り始める日。

    資産の口座の残高は期首残高から続くので、帳簿の開始日から始める。
    カードは、引き落としの仕訳で内訳を計上していた分と重ならないように、利用者が決められる。
    """
    first = first_book_day(ctx)
    pointer = "/booking_started_on"
    if chosen is None or chosen == first:
        return first
    if account_category == "ASSET":
        raise unprocessable(
            "invalid_import_source",
            "預金などの口座では、取引を作り始める日を選べません",
            [(pointer, f"帳簿の開始日（{first}）から始めます")],
        )
    if chosen < first:
        raise unprocessable(
            "invalid_import_source",
            "取引を作り始める日が、帳簿の開始日より前です",
            [(pointer, f"{first} 以後の日にしてください")],
        )
    return chosen


def get_source(ctx: Context, source_id: str) -> ImportSource:
    for item in list_sources(ctx).items:
        if item.id == source_id:
            return item
    raise not_found("取込元")


def create_source(ctx: Context, data: ImportSourceInput) -> ImportSource:
    c, s = ctx.connection, schema.import_source
    start: date | None = None
    if data.ledger_account_code:
        account = accounts.check_account_code(ctx, data.ledger_account_code, "/ledger_account_code")
        if account.category not in ("ASSET", "LIABILITY"):
            raise unprocessable(
                "invalid_import_source",
                "残高を持つ科目を選んでください",
                [("/ledger_account_code", "資産か負債の科目を選んでください")],
            )
        start = _booking_start(ctx, account.category, data.booking_started_on)
    if data.parent_source_id and get_source(ctx, data.parent_source_id).nature != "LEDGER":
        raise unprocessable(
            "invalid_import_source",
            "親の取込元が正しくありません",
            [("/parent_source_id", "口座かカードを選んでください")],
        )
    for column, value, title in (
        (s.c.name, data.name, "同じ名前の取込元があります"),
        (
            s.c.ledger_account_code,
            data.ledger_account_code,
            "この科目は、ほかの取込元が使っています。マスタで、この口座の科目を追加してください",
        ),
        (s.c.external_account_hash, data.external_account_hash, "この口座は登録済みです"),
    ):
        if value and c.execute(select(s.c.id).where(column == value)).first():
            raise conflict("import_source_exists", title)
    source_id = new_id()
    values = {
        **data.model_dump(mode="json"),
        "booking_started_on": start.isoformat() if start else None,
    }
    c.execute(s.insert().values(id=source_id, **values))
    ctx.audit("import_source", source_id, "CREATE", None, values)
    return get_source(ctx, source_id)


def update_source(ctx: Context, source_id: str, patch: ImportSourcePatch) -> ImportSource:
    before = get_source(ctx, source_id)
    values = patch.model_dump(mode="json", exclude_unset=True)
    s = schema.import_source
    if "name" in values:
        same = select(s.c.id).where(s.c.name == values["name"], s.c.id != source_id)
        if values["name"] is None or ctx.connection.execute(same).first():
            raise conflict("import_source_exists", "同じ名前の取込元があります")
    if "booking_started_on" in values:
        _check_new_start(ctx, before, patch.booking_started_on)
    if values:
        ctx.connection.execute(s.update().where(s.c.id == source_id).values(**values))
        ctx.audit("import_source", source_id, "UPDATE", before.model_dump(mode="json"), values)
    return get_source(ctx, source_id)


def _check_new_start(ctx: Context, source: ImportSource, chosen: date | None) -> None:
    if source.ledger_account_code is None or chosen is None:
        raise unprocessable(
            "invalid_import_source",
            "取引を作り始める日が正しくありません",
            [("/booking_started_on", "カードに、日付を指定してください")],
        )
    account = accounts.check_account_code(ctx, source.ledger_account_code, "/booking_started_on")
    _booking_start(ctx, account.category, chosen)
    if source.has_imports and source.booking_started_on and chosen > source.booking_started_on:
        raise conflict(
            "import_source_in_use", "取り込んだ後は、取引を作り始める日を早めることだけができます"
        )


def unbooked_lines(ctx: Context, source_id: str) -> list[str]:
    """取引を作り始める日以後で、まだ取引になっていない明細。"""
    x, i, k = schema.source_line, schema.import_source, schema.transaction_link
    return list(
        ctx.connection.execute(
            select(x.c.id)
            .join(i, i.c.id == x.c.source_id)
            .where(
                i.c.id == source_id,
                i.c.nature == "LEDGER",
                x.c.state == "CONFIRMED",
                x.c.line_date >= i.c.booking_started_on,
                ~exists().where(k.c.source_line_id == x.c.id, k.c.unlinked_at.is_(None)),
            )
            .order_by(x.c.line_date, x.c.id)
        ).scalars()
    )


# 明細


class SourceLine(Output):
    id: str
    source_id: str
    source_name: str
    nature: Nature
    line_date: date
    direction: Direction
    amount: int
    balance_amount: int | None
    kind_code: KindCode
    counterparty: str | None
    description: str | None
    approval_no: str | None
    original_amount: str | None
    original_currency: str | None
    # まだ確定していない利用か
    is_pending: bool
    transaction_id: str | None
    # 承認番号で自動で結び付けたか
    is_auto_linked: bool
    excluded_reason: str | None
    origins: list[LineOrigin]


class LineOrigin(Output):
    """この明細が現れた、取込元のファイルと行。"""

    document_id: str
    file_name: str
    row_no: int


class SourceLinePage(paging.Page):
    items: list[SourceLine]


class SourceLineQuery(Input):
    nature: Nature | None = None
    source_id: str | None = None
    link: Literal["unlinked", "linked", "excluded"] | None = None
    date_from: date | None = None
    date_to: date | None = None
    q: str | None = None


def search_lines(
    ctx: Context, query: SourceLineQuery, cursor: str | None, limit: int
) -> SourceLinePage:
    x, i, k = schema.source_line, schema.import_source, schema.transaction_link
    linked = exists().where(k.c.source_line_id == x.c.id, k.c.unlinked_at.is_(None))
    where: list[ColumnElement[bool]] = [i.c.id == x.c.source_id]
    if query.nature:
        where.append(i.c.nature == query.nature)
    if query.source_id:
        where.append(x.c.source_id == query.source_id)
    if query.link == "linked":
        where.append(linked)
    elif query.link == "unlinked":
        where += [~linked, x.c.excluded_at.is_(None), x.c.state != "SUPERSEDED"]
    elif query.link == "excluded":
        where.append(x.c.excluded_at.is_not(None))
    if query.date_from:
        where.append(x.c.line_date >= query.date_from.isoformat())
    if query.date_to:
        where.append(x.c.line_date <= query.date_to.isoformat())
    if query.q:
        where.append(text_match(query.q))
    c = ctx.connection
    total = c.execute(select(func.count()).select_from(x, i).where(*where)).scalar_one()
    order = (x.c.line_date, x.c.id)
    if (following := paging.after(cursor, order)) is not None:
        where.append(following)
    rows = c.execute(select(*order).where(*where).order_by(*order).limit(limit + 1)).all()
    page = rows[:limit]
    return SourceLinePage(
        items=load_lines(ctx, [r.id for r in page]),
        total=total,
        next_cursor=paging.encode(tuple(page[-1])) if len(rows) > limit else None,
    )


def text_match(q: str) -> ColumnElement[bool]:
    x = schema.source_line
    options: list[ColumnElement[bool]] = [
        x.c.counterparty_raw.contains(q, autoescape=True),
        x.c.description.contains(q, autoescape=True),
    ]
    if norm := normalize(q):
        options.append(x.c.counterparty_norm.contains(norm, autoescape=True))
    return or_(*options)


def load_origins(ctx: Context, ids: Sequence[str]) -> dict[str, list[LineOrigin]]:
    """明細ごとの、取込元のファイルと行。取り込んだ順に並べる。"""
    o, f, d = schema.source_line_origin, schema.import_file, schema.document
    origins: dict[str, list[LineOrigin]] = defaultdict(list)
    for r in ctx.connection.execute(
        select(o.c.source_line_id, d.c.id, d.c.file_name, o.c.row_no)
        .join(f, f.c.id == o.c.import_file_id)
        .join(d, d.c.id == f.c.document_id)
        .where(o.c.source_line_id.in_(ids))
        .order_by(f.c.imported_at)
    ):
        origins[r.source_line_id].append(
            LineOrigin(document_id=r.id, file_name=r.file_name, row_no=r.row_no)
        )
    return origins


def load_lines(ctx: Context, ids: list[str]) -> list[SourceLine]:
    c = ctx.connection
    x, i, k = schema.source_line, schema.import_source, schema.transaction_link
    origins = load_origins(ctx, ids)
    rows = {
        r.id: r
        for r in c.execute(
            select(x, i.c.name.label("source_name"), i.c.nature, k.c.transaction_id, k.c.linked_by)
            .join(i, i.c.id == x.c.source_id)
            .outerjoin(k, and_(k.c.source_line_id == x.c.id, k.c.unlinked_at.is_(None)))
            .where(x.c.id.in_(ids))
        )
    }
    return [
        SourceLine(
            id=r.id,
            source_id=r.source_id,
            source_name=r.source_name,
            nature=r.nature,
            line_date=r.line_date,
            direction=r.direction,
            amount=r.amount,
            balance_amount=r.balance_amount,
            kind_code=r.kind_code,
            counterparty=r.counterparty_raw,
            description=r.description,
            approval_no=r.approval_no,
            original_amount=r.original_amount,
            original_currency=r.original_currency,
            is_pending=r.state == "PENDING",
            transaction_id=r.transaction_id,
            is_auto_linked=r.linked_by == AUTO_LINK_ACTOR,
            excluded_reason=r.excluded_reason,
            origins=origins[r.id],
        )
        for r in (rows[n] for n in ids if n in rows)
    ]


def get_line(ctx: Context, line_id: str) -> SourceLine:
    found = load_lines(ctx, [line_id])
    if not found:
        raise not_found("明細")
    return found[0]


class ExcludeInput(Input):
    reason: str = Field(min_length=1, max_length=200)


def exclude_line(ctx: Context, line_id: str, data: ExcludeInput) -> SourceLine:
    line = get_line(ctx, line_id)
    if line.nature != "DETAIL":
        raise unprocessable(
            "not_excludable", "口座やカードの明細は、残高を合わせるため対象外にできません"
        )
    if line.transaction_id:
        raise conflict("already_linked", "先に結び付けを取り消してください")
    x = schema.source_line
    ctx.connection.execute(
        x.update()
        .where(x.c.id == line_id)
        .values(excluded_at=now_utc(), excluded_reason=data.reason)
    )
    ctx.audit("source_line", line_id, "UPDATE", None, {"excluded_reason": data.reason})
    return get_line(ctx, line_id)
