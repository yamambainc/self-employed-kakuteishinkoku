"""仕訳と、仕訳に関係するもの。"""

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from datetime import date, timedelta
from typing import Any

from service_platform import paging
from sqlalchemy import (
    ColumnElement,
    Connection,
    Row,
    Subquery,
    and_,
    case,
    exists,
    func,
    or_,
    select,
)

from books.domain.statement import Direction, Nature
from books.store import document_handling, schema
from books.types.document_handling import DocumentStatus
from books.types.journal import (
    AdjustmentType,
    DocumentCandidateQuery,
    DocumentCandidates,
    DocumentMatch,
    EntryKind,
    EntryManager,
    EntryPage,
    EntryQuery,
    EntryRef,
    JournalEntry,
    JournalLine,
    LinkedDocument,
    LinkedTransaction,
    ManagerKind,
)

# 参照


def load(connection: Connection, ids: Sequence[str]) -> list[JournalEntry]:
    """ids の順に、関係するデータと一緒に読む。"""
    if not ids:
        return []
    e, x = schema.journal_entry, schema.journal_line
    a, p, t = schema.account, schema.partner, schema.tax_category
    entries = {
        r.id: r for r in connection.execute(select(e).where(e.c.id.in_(ids), e.c.state == "POSTED"))
    }
    lines: dict[str, list[JournalLine]] = defaultdict(list)
    expenses: set[str] = set()
    query = (
        select(
            x,
            a.c.name.label("account_name"),
            a.c.category,
            p.c.name.label("partner_name"),
            t.c.name.label("tax_category_name"),
            x.c.amount.label("gross_amount"),
        )
        .join(a, a.c.code == x.c.account_code)
        .outerjoin(p, p.c.id == x.c.partner_id)
        .outerjoin(t, t.c.code == x.c.tax_category_code)
        .where(x.c.entry_id.in_(ids))
        .order_by(x.c.entry_id, x.c.line_no)
    )
    for r in connection.execute(query):
        if r.category == "EXPENSE":
            expenses.add(r.entry_id)
        lines[r.entry_id].append(
            JournalLine.model_validate({n: r._mapping[n] for n in JournalLine.model_fields})
        )
    for found in lines.values():
        taxes = {n.tax_parent_line_no: n.amount for n in found if n.tax_parent_line_no}
        for n in found:
            n.gross_amount += taxes.get(n.line_no, 0)
    related = {i for r in entries.values() for i in (r.reverses_entry_id, r.corrects_entry_id) if i}
    refs = {
        r.id: EntryRef(id=r.id, entry_no=r.entry_no)
        for r in connection.execute(select(e.c.id, e.c.entry_no).where(e.c.id.in_(related)))
    }
    pointing = connection.execute(
        select(e.c.id, e.c.entry_no, e.c.reverses_entry_id, e.c.corrects_entry_id).where(
            or_(e.c.reverses_entry_id.in_(ids), e.c.corrects_entry_id.in_(ids))
        )
    ).all()
    reversed_by = {r.reverses_entry_id: EntryRef(id=r.id, entry_no=r.entry_no) for r in pointing}
    corrected_by = {r.corrects_entry_id: EntryRef(id=r.id, entry_no=r.entry_no) for r in pointing}
    documents = _documents(connection, ids)
    transactions = _transactions(connection, ids)
    managers = _managers(connection, entries)
    handlings = document_handling.registered(connection, ids)

    def status(entry: Row[Any]) -> DocumentStatus:
        """store.document_handling の has_status と同じ条件。"""
        if documents.get(entry.id):
            return "ATTACHED"
        if entry.kind != "NORMAL" or entry.id in reversed_by or entry.id not in expenses:
            return "NOT_REQUIRED"
        return handlings[entry.id].handling if entry.id in handlings else "UNDECIDED"

    statuses = {i: status(r) for i, r in entries.items()}
    return [
        JournalEntry(
            id=r.id,
            year=r.year,
            entry_no=r.entry_no,
            entry_date=r.entry_date,
            kind=r.kind,
            adjustment_type=r.adjustment_type,
            target_year=r.target_year,
            description=r.description,
            amount=sum(x.amount for x in lines[r.id] if x.side == "DEBIT"),
            lines=lines[r.id],
            reason=r.reason,
            actor=r.actor,
            posted_at=r.posted_at,
            reverses=refs.get(r.reverses_entry_id),
            reversed_by=reversed_by.get(r.id),
            corrects=refs.get(r.corrects_entry_id),
            corrected_by=corrected_by.get(r.id),
            documents=documents[r.id],
            document_status=statuses[r.id],
            no_document_reason=handlings[r.id].reason if statuses[r.id] == "NONE" else None,
            transactions=transactions[r.id],
            managed_by=managers.get(r.id),
            is_changeable=r.kind != "REVERSAL" and r.id not in reversed_by and r.id not in managers,
        )
        for r in (entries[i] for i in ids if i in entries)
    ]


def _managers(connection: Connection, entries: Mapping[str, Row[Any]]) -> dict[str, EntryManager]:
    found = {
        r.id: EntryManager(kind="OPENING", id=str(r.year))
        for r in entries.values()
        if r.kind == "OPENING"
    }
    for row in entries.values():
        if row.adjustment_type in ("DEPRECIATION", "APPORTIONMENT"):
            found[row.id] = EntryManager(kind=row.adjustment_type, id=str(row.target_year))
    a, d, x = schema.fixed_asset, schema.fixed_asset_disposal, schema.fixed_asset_disposal_entry
    v, s = schema.invoice, schema.settlement
    ids = list(entries)
    queries: tuple[tuple[ManagerKind, Any], ...] = (
        ("INVOICE", select(v.c.journal_entry_id, v.c.id).where(v.c.journal_entry_id.in_(ids))),
        ("SETTLEMENT", select(s.c.journal_entry_id, s.c.id).where(s.c.journal_entry_id.in_(ids))),
        (
            "ASSET",
            select(a.c.acquisition_entry_id, a.c.id).where(
                a.c.acquisition_entry_id.in_(ids), a.c.is_converted == 1
            ),
        ),
        (
            "DISPOSAL",
            select(x.c.journal_entry_id, d.c.asset_id)
            .join(d, d.c.id == x.c.disposal_id)
            .where(x.c.journal_entry_id.in_(ids)),
        ),
    )
    for kind, query in queries:
        for entry_id, owner in connection.execute(query):
            found[entry_id] = EntryManager(kind=kind, id=owner)
    return found


def _documents(connection: Connection, ids: Sequence[str]) -> Mapping[str, list[LinkedDocument]]:
    d, k = schema.document, schema.document_link
    found: dict[str, list[LinkedDocument]] = defaultdict(list)
    for r in connection.execute(
        select(k.c.journal_entry_id, d.c.id, d.c.file_name, d.c.media_type)
        .join(d, d.c.id == k.c.document_id)
        .where(k.c.journal_entry_id.in_(ids), k.c.unlinked_at.is_(None), d.c.voided_at.is_(None))
        .order_by(k.c.linked_at, k.c.id)
    ):
        found[r.journal_entry_id].append(
            LinkedDocument(id=r.id, file_name=r.file_name, media_type=r.media_type)
        )
    return found


def _transactions(
    connection: Connection, ids: Sequence[str]
) -> Mapping[str, list[LinkedTransaction]]:
    g, k, s, i = (
        schema.transaction_posting,
        schema.transaction_link,
        schema.source_line,
        schema.import_source,
    )
    t = schema.transaction
    found: dict[str, list[LinkedTransaction]] = defaultdict(list)
    for r in connection.execute(
        select(g.c.journal_entry_id, t.c.id, i.c.name, s.c.line_date, s.c.direction, s.c.amount)
        .join(t, or_(t.c.id == g.c.transaction_id, t.c.merged_into_id == g.c.transaction_id))
        .join(k, and_(k.c.transaction_id == t.c.id, k.c.unlinked_at.is_(None)))
        .join(s, s.c.id == k.c.source_line_id)
        .join(i, and_(i.c.id == s.c.source_id, i.c.nature == Nature.LEDGER))
        .where(g.c.journal_entry_id.in_(ids), g.c.released_at.is_(None))
        .order_by(s.c.line_date, s.c.id)
    ):
        found[r.journal_entry_id].append(
            LinkedTransaction(
                id=r.id,
                source_name=r.name,
                line_date=r.line_date,
                signed_amount=r.amount if r.direction == Direction.IN else -r.amount,
            )
        )
    return found


def search(connection: Connection, query: EntryQuery, cursor: str | None, limit: int) -> EntryPage:
    e, x, a = schema.journal_entry, schema.journal_line, schema.account
    where: list[ColumnElement[bool]] = [e.c.state == "POSTED"]
    if query.date_from:
        where.append(e.c.entry_date >= query.date_from.isoformat())
    if query.date_to:
        where.append(e.c.entry_date <= query.date_to.isoformat())
    # 入力日時は UTC で持つので、日本時間の日付の境目に直して比べる
    if query.posted_from:
        where.append(func.date(e.c.posted_at, "+9 hours") >= query.posted_from.isoformat())
    if query.posted_to:
        where.append(func.date(e.c.posted_at, "+9 hours") <= query.posted_to.isoformat())
    if query.actor:
        where.append(e.c.actor == query.actor)
    if query.q:
        where.append(e.c.description.contains(query.q, autoescape=True))
    on_line: list[ColumnElement[bool]] = []
    if query.min_amount is not None:
        on_line.append(x.c.amount >= query.min_amount)
    if query.max_amount is not None:
        on_line.append(x.c.amount <= query.max_amount)
    if query.partner_id:
        on_line.append(x.c.partner_id == query.partner_id)
    if query.account_code:
        on_line.append(x.c.account_code == query.account_code)
    if query.account_category:
        on_line.append(a.c.category == query.account_category)
    if on_line:
        where.append(exists().where(x.c.entry_id == e.c.id, a.c.code == x.c.account_code, *on_line))
    if query.has_document is not None:
        linked = document_handling.has_document()
        where.append(linked if query.has_document else ~linked)
    if query.document_status is not None:
        where.append(document_handling.has_status(query.document_status))
    if query.ids is not None:
        where.append(e.c.id.in_(query.ids))
    if query.effective_only:
        other = e.alias()
        where += [e.c.kind != "REVERSAL", ~exists().where(other.c.reverses_entry_id == e.c.id)]

    total = connection.execute(select(func.count()).select_from(e).where(*where)).scalar_one()
    order = (e.c.entry_date, e.c.entry_no, e.c.id)
    if (following := paging.after(cursor, order)) is not None:
        where.append(following)
    rows = connection.execute(select(*order).where(*where).order_by(*order).limit(limit + 1)).all()
    page = rows[:limit]
    return EntryPage(
        items=load(connection, [r.id for r in page]),
        total=total,
        next_cursor=paging.encode(tuple(page[-1])) if len(rows) > limit else None,
    )


def document_candidates(
    connection: Connection, query: DocumentCandidateQuery, limit: int
) -> DocumentCandidates:
    """証憑を結び付ける仕訳の候補。打ち消した仕訳、反対仕訳、開始仕訳を除く。

    金額が一致するもの、証憑の無い経費、日付の近さ、金額の近さ、新しさの順に並べる。
    """
    e, x, p = schema.journal_entry, schema.journal_line, schema.partner
    other = e.alias()
    where: list[ColumnElement[bool]] = [
        e.c.state == "POSTED",
        e.c.kind.not_in(("REVERSAL", "OPENING")),
        ~exists().where(other.c.reverses_entry_id == e.c.id),
    ]
    if query.q:
        where.append(
            or_(
                e.c.description.contains(query.q, autoescape=True),
                exists().where(
                    x.c.entry_id == e.c.id,
                    p.c.id == x.c.partner_id,
                    p.c.name.contains(query.q, autoescape=True),
                ),
            )
        )
    total = connection.execute(select(func.count()).select_from(e).where(*where)).scalar_one()
    status = document_handling.has_status
    priority = case(
        (status("UNDECIDED"), 0),
        (or_(status("PAPER"), status("NONE")), 1),
        (status("NOT_REQUIRED"), 2),
        else_=3,
    )
    found = select(e.c.id).where(*where)
    order: list[ColumnElement[Any]] = [priority]
    if query.day is not None:
        order.append(
            func.abs(func.julianday(e.c.entry_date) - func.julianday(query.day.isoformat()))
        )
    if query.amount is not None:
        distance = _amount_distance(query.amount)
        found = found.join(distance, distance.c.entry_id == e.c.id)
        order = [distance.c.value != 0, *order, distance.c.value]
    ids = connection.execute(
        found.order_by(*order, e.c.entry_date.desc(), e.c.entry_no.desc(), e.c.id).limit(limit)
    ).scalars()
    return DocumentCandidates(items=load(connection, list(ids)), total=total)


# 証憑の日付から、これより離れた経費は、ほかの仕訳より優先しない
_EXPENSE_DAYS = 60
# 支払いが仕訳になる日の、証憑の日付との差。カードや請求書の支払いは、翌々月になることがある
_NEAR_DAYS = (-7, 60)


def match_document(
    connection: Connection, amount: int, day: date | None, *, is_strict: bool = False
) -> DocumentMatch:
    """額が amount と一致する仕訳のうち、証憑を結び付けるのに最も合うもの。

    仕訳の合計との一致、証憑の扱いが決まっていない経費、日付の近さ、新しさの順に選ぶ。
    is_strict なら、合計が一致し、日付が day に近い仕訳だけから選ぶ。
    """
    e, y = schema.journal_entry, schema.fiscal_year
    other = e.alias()
    distance = _amount_distance(amount)
    has_document = document_handling.has_document()
    matched = (
        select(
            e.c.id,
            distance.c.total,
            has_document.label("has_document"),
            (y.c.state == "CLOSED").label("is_closed"),
        )
        .join(distance, distance.c.entry_id == e.c.id)
        .join(y, y.c.year == e.c.year)
        .where(
            e.c.state == "POSTED",
            e.c.kind.not_in(("REVERSAL", "OPENING")),
            ~exists().where(other.c.reverses_entry_id == e.c.id),
            distance.c.value == 0,
        )
    )
    if is_strict and day is not None:
        first, last = (day + timedelta(days=n) for n in _NEAR_DAYS)
        matched = matched.where(
            e.c.entry_date.between(first.isoformat(), last.isoformat()),
            distance.c.total == amount,
        )
    is_expense = document_handling.has_status("UNDECIDED")
    order: list[ColumnElement[Any]] = [has_document, y.c.state == "CLOSED"]
    order.append(distance.c.total != amount)
    if day is None:
        order.append(~is_expense)
    else:
        days = func.abs(func.julianday(e.c.entry_date) - func.julianday(day.isoformat()))
        order += [~and_(is_expense, days <= _EXPENSE_DAYS), days]
    rows = connection.execute(
        matched.order_by(*order, e.c.entry_date.desc(), e.c.entry_no.desc(), e.c.id)
    ).all()
    free = [r for r in rows if not r.has_document and not r.is_closed]
    if free:
        return DocumentMatch(
            entry=load(connection, [free[0].id])[0],
            amount=amount,
            matched_by="TOTAL" if free[0].total == amount else "LINE",
            other_count=len(free) - 1,
            unavailable=None,
        )
    # 締めていない年分の仕訳があれば、証憑があることが理由になる
    is_closed = bool(rows) and all(r.is_closed for r in rows)
    return DocumentMatch(
        entry=None,
        amount=amount if rows else None,
        matched_by=None,
        other_count=0,
        unavailable=("YEAR_CLOSED" if is_closed else "HAS_DOCUMENT") if rows else None,
    )


def _amount_distance(amount: int) -> Subquery:
    """仕訳ごとの、amount との差。仕訳の合計と、税込の各行のうち、近いほうで比べる。

    振込手数料を足した支払いなどでは、合計が証憑の金額と合わないため。
    """
    x = schema.journal_line
    tax = x.alias()
    gross = x.c.amount + func.coalesce(
        select(func.sum(tax.c.amount))
        .where(tax.c.entry_id == x.c.entry_id, tax.c.tax_parent_line_no == x.c.line_no)
        .scalar_subquery(),
        0,
    )
    # 分けた消費税の行は、本体の行に足したので比べない
    by_line = func.min(case((x.c.tax_parent_line_no.is_(None), func.abs(gross - amount))))
    total = func.sum(case((x.c.side == "DEBIT", x.c.amount), else_=0))
    return (
        select(
            x.c.entry_id,
            total.label("total"),
            func.min(by_line, func.abs(total - amount)).label("value"),
        )
        .group_by(x.c.entry_id)
        .subquery()
    )


def find_opening(connection: Connection, year: int) -> str | None:
    """打ち消していない、開始仕訳の ID。"""
    e = schema.journal_entry
    other = e.alias()
    return connection.execute(
        select(e.c.id).where(
            e.c.year == year,
            e.c.kind == "OPENING",
            e.c.state == "POSTED",
            ~exists().where(other.c.reverses_entry_id == e.c.id),
        )
    ).scalar()


def active_adjustments(connection: Connection, year: int, kind: AdjustmentType) -> list[str]:
    """year 年分を対象とする、kind の決算の仕訳の ID。日付と番号の順。打ち消した仕訳を除く。

    計算から作ったものと、消費税の計算を止めた年分で利用者が登録したものがある。
    """
    e = schema.journal_entry
    r = e.alias()
    return list(
        connection.execute(
            select(e.c.id)
            .outerjoin(r, r.c.reverses_entry_id == e.c.id)
            .where(
                e.c.target_year == year,
                e.c.adjustment_type == kind,
                e.c.state == "POSTED",
                r.c.id.is_(None),
            )
            .order_by(e.c.entry_date, e.c.entry_no)
        ).scalars()
    )


def posted_in(connection: Connection, year: int) -> list[str]:
    """year の仕訳の ID。日付と番号の順。打ち消した仕訳も返す。"""
    e = schema.journal_entry
    return list(
        connection.execute(
            select(e.c.id)
            .where(e.c.year == year, e.c.state == "POSTED")
            .order_by(e.c.entry_date, e.c.entry_no)
        ).scalars()
    )


def posted_span(connection: Connection, year: int) -> tuple[str | None, str | None]:
    """year の仕訳の、最初と最後の入力日時。"""
    e = schema.journal_entry
    first, last = connection.execute(
        select(func.min(e.c.posted_at), func.max(e.c.posted_at)).where(
            e.c.year == year, e.c.state == "POSTED"
        )
    ).one()
    return first, last


def using_accounts(connection: Connection, year: int, account_codes: Collection[str]) -> set[str]:
    """account_codes の科目を使った仕訳の ID。開始仕訳、反対仕訳、打ち消した仕訳を除く。"""
    x, undone = schema.posted_line, schema.journal_entry.alias()
    return set(
        connection.execute(
            select(x.c.entry_id)
            .outerjoin(undone, undone.c.reverses_entry_id == x.c.entry_id)
            .where(
                x.c.year == year,
                x.c.kind.in_(("NORMAL", "ADJUSTMENT")),
                x.c.account_code.in_(account_codes),
                undone.c.id.is_(None),
            )
        ).scalars()
    )


# 登録


def insert(
    connection: Connection,
    entry_id: str,
    lines: Sequence[tuple[str, Mapping[str, Any]]],
    *,
    entry_date: date,
    kind: EntryKind,
    description: str,
    actor: str,
    posted_at: str,
    corrects_entry_id: str | None = None,
    reverses_entry_id: str | None = None,
    reason: str | None = None,
    adjustment_type: AdjustmentType | None = None,
    target_year: int | None = None,
) -> None:
    """行を ID と列の値の組で受け取り、年分の次の番号を付けて確定する。"""
    e = schema.journal_entry
    connection.execute(
        e.insert().values(
            id=entry_id,
            year=entry_date.year,
            entry_date=entry_date.isoformat(),
            kind=kind,
            state="BUILDING",
            description=description,
            actor=actor,
            corrects_entry_id=corrects_entry_id,
            reverses_entry_id=reverses_entry_id,
            reason=reason,
            adjustment_type=adjustment_type,
            target_year=target_year,
        )
    )
    # 行ごとに違う列を、空で補ってそろえ、1 回で登録する
    columns = {name for _, line in lines for name in line}
    connection.execute(
        schema.journal_line.insert(),
        [
            {
                "id": line_id,
                "entry_id": entry_id,
                "line_no": no,
                **{name: line.get(name) for name in columns},
            }
            for no, (line_id, line) in enumerate(lines, 1)
        ],
    )
    last = connection.execute(
        select(func.coalesce(func.max(e.c.entry_no), 0)).where(e.c.year == entry_date.year)
    ).scalar_one()
    connection.execute(
        e.update()
        .where(e.c.id == entry_id)
        .values(state="POSTED", entry_no=last + 1, posted_at=posted_at)
    )


def reversed_lines(
    connection: Connection, entry_ids: Collection[str]
) -> Mapping[str, list[dict[str, Any]]]:
    """仕訳ごとの、反対仕訳の行。貸借を入れ替え、ほかの列は写す。支払う計上は指さない。"""
    x = schema.journal_line
    opposite = {"DEBIT": "CREDIT", "CREDIT": "DEBIT"}
    copied = [
        c.name
        for c in x.columns
        if c.name not in ("id", "entry_id", "line_no", "side", "settles_line_id")
    ]
    found: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in connection.execute(
        select(x).where(x.c.entry_id.in_(entry_ids)).order_by(x.c.entry_id, x.c.line_no)
    ):
        found[row.entry_id].append(
            {"side": opposite[row.side], **{n: row._mapping[n] for n in copied}}
        )
    return found


def active_payments(
    connection: Connection, entry_ids: Collection[str]
) -> Mapping[str, list[EntryRef]]:
    """仕訳ごとの、その計上を支払った仕訳。打ち消した仕訳を除く。"""
    e, x = schema.journal_entry, schema.journal_line
    accrual, undone = x.alias(), e.alias()
    found: dict[str, list[EntryRef]] = defaultdict(list)
    for r in connection.execute(
        select(accrual.c.entry_id.label("accrual_id"), e.c.id, e.c.entry_no)
        .join(x, x.c.settles_line_id == accrual.c.id)
        .join(e, e.c.id == x.c.entry_id)
        .where(
            accrual.c.entry_id.in_(entry_ids),
            ~exists().where(undone.c.reverses_entry_id == e.c.id),
        )
        .distinct()
        .order_by(e.c.entry_date, e.c.entry_no)
    ):
        found[r.accrual_id].append(EntryRef(id=r.id, entry_no=r.entry_no))
    return found


def _posted_by(entry_ids: Collection[str]) -> ColumnElement[bool]:
    p = schema.transaction_posting
    return and_(p.c.journal_entry_id.in_(entry_ids), p.c.released_at.is_(None))


def posting_count(connection: Connection, entry_ids: Collection[str]) -> int:
    """仕訳に対応する取引の数。まとめた取引は 1 件と数える。"""
    p = schema.transaction_posting
    return connection.execute(
        select(func.count()).select_from(p).where(_posted_by(entry_ids))
    ).scalar_one()


def release_postings(connection: Connection, entry_ids: Collection[str], released_at: str) -> None:
    """取引との対応を外す。"""
    p = schema.transaction_posting
    connection.execute(p.update().where(_posted_by(entry_ids)).values(released_at=released_at))


# 証憑


def is_linkable_document(connection: Connection, document_id: str) -> bool:
    """登録済みで、無効にしていない証憑か。取り込んだ明細のファイルを除く。"""
    d = schema.document
    row = connection.execute(select(d).where(d.c.id == document_id)).one_or_none()
    return row is not None and not row.voided_at and row.kind != "IMPORT_FILE"


def is_document_linked(connection: Connection, entry_id: str, document_id: str) -> bool:
    k = schema.document_link
    linked = select(k.c.id).where(
        k.c.document_id == document_id,
        k.c.journal_entry_id == entry_id,
        k.c.unlinked_at.is_(None),
    )
    return connection.execute(linked).first() is not None


def insert_document_link(
    connection: Connection,
    link_id: str,
    entry_id: str,
    document_id: str,
    *,
    linked_at: str,
    linked_by: str,
) -> None:
    connection.execute(
        schema.document_link.insert().values(
            id=link_id,
            document_id=document_id,
            journal_entry_id=entry_id,
            linked_at=linked_at,
            linked_by=linked_by,
        )
    )
