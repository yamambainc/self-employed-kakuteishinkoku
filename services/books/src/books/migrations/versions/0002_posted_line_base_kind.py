"""仕訳の行のビューに、期首残高と決算の仕訳を見分ける列を足す"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

STATEMENTS = (
    "DROP VIEW posted_line",
    "CREATE VIEW posted_line AS SELECT l.*, e.year, e.entry_no, e.entry_date, e.kind, coalesce(o.kind, e.kind) AS base_kind, e.description, e.posted_at, e.reverses_entry_id, CASE l.side WHEN 'DEBIT' THEN l.amount ELSE -l.amount END AS signed_amount FROM journal_line l JOIN journal_entry e ON e.id = l.entry_id LEFT JOIN journal_entry o ON o.id = e.reverses_entry_id WHERE e.state = 'POSTED'",
)


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    raise NotImplementedError("戻すときは、バックアップから復元する")
