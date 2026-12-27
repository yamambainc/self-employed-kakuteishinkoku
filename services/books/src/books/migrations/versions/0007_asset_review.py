"""固定資産でないと確かめた記録"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

# トリガー。後の版で定義が変わっても、この版の内容を保つために、文字列のまま置く
STATEMENTS = (
    "CREATE TRIGGER asset_review_no_update BEFORE UPDATE ON asset_review FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'asset_review_is_append_only'); END",
    "CREATE TRIGGER asset_review_no_delete BEFORE DELETE ON asset_review FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'asset_review_is_append_only'); END",
    "CREATE TRIGGER asset_review_no_replace_insert BEFORE INSERT ON asset_review FOR EACH ROW WHEN EXISTS (SELECT 1 FROM asset_review o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.entry_id = NEW.entry_id))) BEGIN SELECT RAISE(ABORT, 'asset_review_already_exists'); END",
    "CREATE TRIGGER asset_review_no_replace_update BEFORE UPDATE ON asset_review FOR EACH ROW WHEN EXISTS (SELECT 1 FROM asset_review o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.entry_id = NEW.entry_id))) BEGIN SELECT RAISE(ABORT, 'asset_review_already_exists'); END",
)


def upgrade() -> None:
    op.create_table(
        "asset_review",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("entry_id", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("reviewed_at", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["entry_id"], ["journal_entry.id"], name=op.f("fk_asset_review_entry_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_asset_review")),
        sa.UniqueConstraint("entry_id", name=op.f("uq_asset_review_entry_id")),
        sqlite_strict=True,
    )
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    raise NotImplementedError("戻すときは、バックアップから復元する")
