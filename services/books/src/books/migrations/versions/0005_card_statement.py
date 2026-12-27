"""カードの承認番号と、後から分かる口座番号"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

# トリガーとビュー。後の版で定義が変わっても、この版の内容を保つために、文字列のまま置く
STATEMENTS = (
    "DROP TRIGGER import_source_fixed_columns",
    "CREATE TRIGGER import_source_fixed_columns BEFORE UPDATE ON import_source FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.nature IS NOT OLD.nature OR NEW.ledger_account_code IS NOT OLD.ledger_account_code OR NEW.parent_source_id IS NOT OLD.parent_source_id BEGIN SELECT RAISE(ABORT, 'import_source_is_fixed'); END",
    "CREATE TRIGGER import_source_account_is_fixed BEFORE UPDATE ON import_source FOR EACH ROW WHEN OLD.external_account_hash IS NOT NULL AND NEW.external_account_hash IS NOT OLD.external_account_hash BEGIN SELECT RAISE(ABORT, 'import_source_is_fixed'); END",
)


def upgrade() -> None:
    op.add_column("source_line", sa.Column("approval_no", sa.Text(), nullable=True))
    op.add_column("source_line", sa.Column("terminal_id", sa.Text(), nullable=True))
    op.create_index(
        op.f("ix_source_line_approval_no"), "source_line", ["approval_no"], unique=False
    )
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    raise NotImplementedError("戻すときは、バックアップから復元する")
