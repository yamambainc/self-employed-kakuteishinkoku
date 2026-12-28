"""取引と明細を結び付けるときの検査で、口座のすべての明細を調べない"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

STATEMENTS = (
    "DROP TRIGGER transaction_link_one_line_per_ledger",
    "CREATE TRIGGER transaction_link_one_line_per_ledger BEFORE INSERT ON transaction_link FOR EACH ROW WHEN EXISTS (SELECT 1 FROM transaction_link l JOIN source_line a ON a.id = l.source_line_id JOIN source_line b ON b.id = NEW.source_line_id JOIN import_source s ON s.id = a.source_id WHERE l.transaction_id = NEW.transaction_id AND l.unlinked_at IS NULL AND s.nature = 'LEDGER' AND +a.source_id = b.source_id) BEGIN SELECT RAISE(ABORT, 'transaction_has_line_of_source'); END",
)


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    raise NotImplementedError("戻すときは、バックアップから復元する")
