"""ZIP に入れる証憑の、パスと一覧に使う値。"""

from collections import defaultdict
from dataclasses import dataclass
from itertools import groupby

from sqlalchemy import Connection, exists, select

from books.store import schema
from books.store.document_handling import has_status
from books.types.document_handling import Handling


@dataclass(frozen=True)
class ExportedDocument:
    id: str
    kind: str
    object_key: str
    sha256: str
    byte_size: int
    file_name: str
    media_type: str
    created_at: str
    is_paper_copy: bool
    transaction_date: str | None
    amount: int | None
    partner_id: str | None
    partner_name: str | None
    void_reason: str | None
    lost_at: str | None
    # 取込元のファイルだけ
    source_id: str | None
    source_name: str | None
    period_from: str | None
    period_to: str | None
    # 保存した帳簿だけ
    closed_year: int | None
    revision: int | None
    is_withdrawn: bool


@dataclass(frozen=True)
class LinkedEntry:
    entry_date: str
    entry_no: int | None
    description: str


def documents(connection: Connection) -> list[ExportedDocument]:
    """無効にしたものと、締めを解除した帳簿も含む、すべての証憑。取引日の順。"""
    d, p, f, i = schema.document, schema.partner, schema.import_file, schema.import_source
    g, s = schema.closing_ledger, schema.closing_snapshot
    x = schema.platform.document_file_loss
    rows = connection.execute(
        select(
            d,
            p.c.name.label("partner_name"),
            i.c.id.label("source_id"),
            i.c.name.label("source_name"),
            f.c.period_from,
            f.c.period_to,
            s.c.year.label("closed_year"),
            s.c.revision,
            s.c.withdrawn_at,
            x.c.confirmed_at.label("lost_at"),
        )
        .outerjoin(p, p.c.id == d.c.counterparty)
        .outerjoin(f, f.c.document_id == d.c.id)
        .outerjoin(i, i.c.id == f.c.source_id)
        .outerjoin(g, g.c.document_id == d.c.id)
        .outerjoin(s, s.c.id == g.c.snapshot_id)
        .outerjoin(x, (x.c.document_id == d.c.id) & x.c.found_at.is_(None))
        .order_by(d.c.transaction_date, d.c.id)
    )
    return [
        ExportedDocument(
            id=r.id,
            kind=r.kind,
            object_key=r.object_key,
            sha256=r.sha256,
            byte_size=r.byte_size,
            file_name=r.file_name,
            media_type=r.media_type,
            created_at=r.created_at,
            is_paper_copy=r.received_as == "PAPER_COPY",
            transaction_date=r.transaction_date,
            amount=r.amount,
            partner_id=r.counterparty,
            partner_name=r.partner_name,
            void_reason=r.void_reason,
            lost_at=r.lost_at,
            source_id=r.source_id,
            source_name=r.source_name,
            period_from=r.period_from,
            period_to=r.period_to,
            closed_year=r.closed_year,
            revision=r.revision,
            is_withdrawn=r.withdrawn_at is not None,
        )
        for r in rows
    ]


def linked_entries(connection: Connection) -> dict[str, list[LinkedEntry]]:
    """証憑の ID ごとの、打ち消されていない仕訳。仕訳の日付の順。"""
    k, e = schema.document_link, schema.journal_entry
    reversal = e.alias()
    found: dict[str, list[LinkedEntry]] = defaultdict(list)
    for r in connection.execute(
        select(k.c.document_id, e.c.entry_date, e.c.entry_no, e.c.description)
        .join(e, e.c.id == k.c.journal_entry_id)
        .where(
            k.c.unlinked_at.is_(None),
            ~exists().where(reversal.c.reverses_entry_id == e.c.id),
        )
        .order_by(e.c.entry_date, e.c.entry_no)
    ):
        found[r.document_id].append(LinkedEntry(r.entry_date, r.entry_no, r.description))
    return found


@dataclass(frozen=True)
class ExpenseWithoutFile:
    """証憑のファイルが付いていない、経費の仕訳。"""

    year: int
    entry_no: int
    entry_date: str
    description: str
    # 経費の行の合計。経費を減らす行は引く
    expense_amount: int
    # 借方の合計。画面の仕訳の金額と同じ
    total_amount: int
    accounts: tuple[str, ...]
    partners: tuple[str, ...]
    # 決まっていなければ None
    handling: Handling | None
    reason: str | None
    decided_at: str | None


def expenses_without_file(connection: Connection) -> list[ExpenseWithoutFile]:
    """証憑の扱いを決める対象の仕訳。日付の順。"""
    e, x, a = schema.journal_entry, schema.journal_line, schema.account
    p, h = schema.partner, schema.document_handling
    undecided, paper, none = (has_status(s) for s in ("UNDECIDED", "PAPER", "NONE"))
    # 条件も仕訳の行と科目を使うので、対象を先に決める
    wanted = connection.execute(select(e.c.id).where(undecided | paper | none)).scalars().all()
    rows = connection.execute(
        select(
            e,
            x.c.side,
            x.c.amount,
            a.c.name.label("account_name"),
            a.c.category,
            p.c.name.label("partner_name"),
            h.c.handling,
            h.c.reason.label("no_document_reason"),
            h.c.decided_at,
        )
        .join(x, x.c.entry_id == e.c.id)
        .join(a, a.c.code == x.c.account_code)
        .outerjoin(p, p.c.id == x.c.partner_id)
        .outerjoin(h, h.c.entry_id == e.c.id)
        .where(e.c.id.in_(wanted))
        .order_by(e.c.entry_date, e.c.entry_no, x.c.line_no)
    )
    found = []
    for _, group in groupby(rows, key=lambda r: r.id):
        lines = list(group)
        first = lines[0]
        expenses = [r for r in lines if r.category == "EXPENSE"]
        found.append(
            ExpenseWithoutFile(
                year=first.year,
                entry_no=first.entry_no,
                entry_date=first.entry_date,
                description=first.description,
                expense_amount=sum(r.amount if r.side == "DEBIT" else -r.amount for r in expenses),
                total_amount=sum(r.amount for r in lines if r.side == "DEBIT"),
                accounts=tuple(dict.fromkeys(r.account_name for r in expenses)),
                partners=tuple(dict.fromkeys(r.partner_name for r in lines if r.partner_name)),
                handling=first.handling,
                reason=first.no_document_reason,
                decided_at=first.decided_at,
            )
        )
    return found
