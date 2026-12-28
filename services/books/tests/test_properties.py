"""どの入力でも成り立つ性質。"""

import hashlib
import io
from collections import Counter
from datetime import date, timedelta
from typing import Any

import pytest
from books.adapters.registry import StatementFormat
from books.domain.coverage import Coverage, missing_periods
from books.domain.names import normalize
from books.domain.statement import Check, Direction, KindCode, Statement, StatementLine
from books.store import integrity
from books.types.journal import CorrectionInput, EntryContent, LineInput, ReversalInput
from books.types.transactions import TransactionQuery
from books.usecase import imports, journal, sources, transactions
from books.usecase.context import Context
from conftest import Api, examples
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from service_platform.files import Received
from sqlalchemy import text

START = date(2026, 4, 1)
DAYS = 12
SHARED = settings(
    max_examples=examples(60),
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)

Movement = tuple[int, int]  # 開始からの日数、符号付きの額
movements = st.lists(
    st.tuples(st.integers(0, DAYS - 1), st.sampled_from([-300, -200, -100, 100, 300])), max_size=20
).map(lambda rows: sorted(rows, key=lambda r: r[0]))
windows = st.lists(
    st.tuples(st.integers(0, DAYS - 1), st.integers(0, DAYS - 1), st.integers(0, 2)).map(
        lambda w: (min(w[:2]), max(w[:2]), w[2])
    ),
    min_size=1,
    max_size=5,
)


def _statement(rows: list[Movement], first: int, last: int, delay: int) -> Statement:
    """rows のうち、期間の分だけが入った明細。delay が 0 なら、最後の日の途中で作ったファイル。"""
    opening = 10_000 + sum(a for d, a in rows if d < first)
    inside = [r for r in rows if first <= r[0] <= last]
    if delay == 0:
        on_last = [r for r in inside if r[0] == last]
        inside = [r for r in inside if r[0] < last] + on_last[: len(on_last) // 2]
    balance = opening
    lines = []
    for no, (day, amount) in enumerate(inside, 2):
        balance += amount
        lines.append(
            StatementLine(
                row_no=no,
                line_date=START + timedelta(days=day),
                direction=Direction.IN if amount > 0 else Direction.OUT,
                amount=abs(amount),
                kind_code=KindCode.OTHER,
                raw=(),
                balance_amount=balance,
            )
        )
    return Statement(
        account_identity="test",
        account_label="999",
        period_from=START + timedelta(days=first),
        period_to=START + timedelta(days=last),
        exported_on=START + timedelta(days=last + delay),
        opening_amount=opening,
        closing_amount=balance,
        lines=lines,
        checks=(Check.BALANCE,),
    )


@pytest.fixture
def account(api: Api) -> Api:
    api.post(
        "/import-sources",
        {
            "name": "口座",
            "nature": "LEDGER",
            "ledger_account_code": "ordinary_deposit",
            "external_account_hash": hashlib.sha256(b"test").hexdigest(),
        },
    )
    return api


@SHARED
@given(rows=movements, files=windows)
def test_any_order_of_overlapping_files_gives_the_same_lines(
    account: Api, rows: list[Movement], files: list[tuple[int, int, int]]
) -> None:
    with account.services.database.rehearse() as connection:
        ctx = Context(connection, "ui")
        for no, (first, last, delay) in enumerate([*files, (0, DAYS - 1, 1)]):
            digest = hashlib.sha256(str(no).encode()).hexdigest()
            received = Received(io.BytesIO(b"x"), "a.csv", digest, 1, "text/csv")
            statement = _statement(rows, first, last, delay)
            imports.run(
                ctx, received, StatementFormat.GMO_AOZORA_ZENGIN, statement, None, dry_run=False
            )
        stored = connection.execute(
            text("SELECT line_date, direction, amount FROM source_line")
        ).all()
        wanted = [
            ((START + timedelta(days=d)).isoformat(), "IN" if a > 0 else "OUT", abs(a))
            for d, a in rows
        ]
        assert Counter(tuple(r) for r in stored) == Counter(wanted)
        page = transactions.search(ctx, TransactionQuery(), None, 200)
        assert page.total == len(rows)
        assert "missing_transaction" not in integrity.check(connection)
        missing = missing_periods(sources.coverages(ctx, sources.list_sources(ctx).items[0].id))
        assert missing == []


actions = st.lists(
    st.tuples(st.sampled_from(["add", "correct", "reverse"]), st.integers(0, 9), st.integers(1, 9)),
    max_size=15,
)


def _content(amount: int) -> EntryContent:
    return EntryContent(
        entry_date=date(2026, 4, 10),
        lines=[
            LineInput(side="DEBIT", account_code="supplies", amount=amount * 110),
            LineInput(side="DEBIT", account_code="owner_draw", amount=amount),
            LineInput(side="CREDIT", account_code="cash", amount=amount * 111),
        ],
    )


@SHARED
@given(steps=actions)
def test_books_stay_balanced_through_any_changes(api: Api, steps: list[Any]) -> None:
    with api.services.database.rehearse() as connection:
        ctx = Context(connection, "ui")
        current: dict[str, int] = {}
        for action, target, amount in steps:
            ids = list(current)
            if action == "add" or not ids:
                current[journal.post(ctx, _content(amount), kind="NORMAL")] = amount
                continue
            entry_id = ids[target % len(ids)]
            del current[entry_id]
            if action == "reverse":
                transactions.reverse_entry(ctx, entry_id, ReversalInput(reason="x"))
            else:
                change = CorrectionInput(reason="x", entry=_content(amount))
                current[transactions.correct_entry(ctx, entry_id, change).entry.id] = amount

        def rows(sql: str) -> list[Any]:
            return list(connection.execute(text(sql)))

        assert all(
            total == 0
            for (total,) in rows("SELECT sum(signed_amount) FROM posted_line GROUP BY entry_id")
        )
        # 打ち消した仕訳と反対仕訳は、科目と税区分ごとに 0 になる
        assert all(
            total == 0
            for (total,) in rows(
                "SELECT sum(l.signed_amount) FROM posted_line l JOIN journal_entry e "
                "ON e.id = l.entry_id LEFT JOIN journal_entry r ON r.reverses_entry_id = e.id "
                "WHERE e.kind = 'REVERSAL' OR r.id IS NOT NULL "
                "GROUP BY coalesce(e.reverses_entry_id, e.id), l.account_code"
            )
        )
        supplies = rows(
            "SELECT coalesce(sum(signed_amount), 0) FROM posted_line "
            "WHERE account_code = 'supplies'"
        )[0][0]
        assert supplies == sum(current.values()) * 110
        numbers = [n for (n,) in rows("SELECT entry_no FROM journal_entry ORDER BY entry_no")]
        assert numbers == list(range(1, len(numbers) + 1))


@given(name=st.text(max_size=30))
def test_normalizing_twice_changes_nothing(name: str) -> None:
    assert normalize(normalize(name)) == normalize(name)


@pytest.mark.parametrize(
    ("raw", "norm"),
    [
        ("ｶ)ｶｸｳｼﾖｳｼﾞ", "カクウシヨウジ"),
        ("カクウショウジ（カ", "カクウシヨウジ"),
        ("株式会社 架空商事", "架空商事"),
        ("(株)架空商事", "架空商事"),
        ("ｺ-ﾋ-", "コーヒー"),
        ("コーヒー", "コーヒー"),
        ("ＡＢＣ．Ｃｏ", "ABCCO"),
    ],
)
def test_names_are_compared_without_notation(raw: str, norm: str) -> None:
    assert normalize(raw) == norm


def test_day_of_export_is_incomplete() -> None:
    whole = Coverage(START, START + timedelta(days=5), START + timedelta(days=5), 0)
    end = START + timedelta(days=5)
    assert missing_periods([whole], START, end) == [(end, end)]
