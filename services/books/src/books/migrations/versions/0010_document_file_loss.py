"""証憑のファイルが無いことを確かめた記録"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

# トリガーとビュー。後の版で定義が変わっても、この版の内容を保つために、文字列のまま置く
STATEMENTS = (
    "CREATE TRIGGER document_file_loss_no_replace_insert BEFORE INSERT ON document_file_loss FOR EACH ROW WHEN EXISTS (SELECT 1 FROM document_file_loss o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.document_id = NEW.document_id AND o.found_at IS NULL AND NEW.found_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'document_file_loss_already_exists'); END",
    "CREATE TRIGGER document_file_loss_no_replace_update BEFORE UPDATE ON document_file_loss FOR EACH ROW WHEN EXISTS (SELECT 1 FROM document_file_loss o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.document_id = NEW.document_id AND o.found_at IS NULL AND NEW.found_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'document_file_loss_already_exists'); END",
    "CREATE TRIGGER document_file_loss_no_delete BEFORE DELETE ON document_file_loss FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'document_file_loss_is_not_deletable'); END",
    "CREATE TRIGGER document_file_loss_fixed_columns BEFORE UPDATE ON document_file_loss FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.document_id IS NOT OLD.document_id OR NEW.confirmed_at IS NOT OLD.confirmed_at OR NEW.actor IS NOT OLD.actor BEGIN SELECT RAISE(ABORT, 'document_file_loss_is_fixed'); END",
    "CREATE TRIGGER document_file_loss_closed BEFORE UPDATE ON document_file_loss FOR EACH ROW WHEN OLD.found_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'document_file_loss_is_closed'); END",
)


def upgrade() -> None:
    op.create_table(
        "document_file_loss",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("document_id", sa.Text(), nullable=False),
        sa.Column("confirmed_at", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("found_at", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["document_id"], ["document.id"], name=op.f("fk_document_file_loss_document_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_file_loss")),
        sqlite_strict=True,
    )
    op.create_index(
        "uq_document_file_loss_active",
        "document_file_loss",
        ["document_id"],
        unique=True,
        sqlite_where=sa.text("found_at IS NULL"),
    )
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    raise NotImplementedError("戻すときは、バックアップから復元する")
