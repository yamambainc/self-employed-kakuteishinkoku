"""証憑のファイルが無い経費の扱い"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

# トリガーとビュー。後の版で定義が変わっても、この版の内容を保つために、文字列のまま置く
STATEMENTS = (
    "CREATE TRIGGER document_handling_fixed_columns BEFORE UPDATE ON document_handling FOR EACH ROW WHEN NEW.entry_id IS NOT OLD.entry_id BEGIN SELECT RAISE(ABORT, 'document_handling_is_fixed'); END",
    "CREATE TRIGGER document_handling_insert_closed_year BEFORE INSERT ON document_handling FOR EACH ROW WHEN (SELECT y.state FROM journal_entry e JOIN fiscal_year y ON y.year = e.year WHERE e.id = NEW.entry_id) = 'CLOSED' BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END",
    "CREATE TRIGGER document_handling_update_closed_year BEFORE UPDATE ON document_handling FOR EACH ROW WHEN (SELECT y.state FROM journal_entry e JOIN fiscal_year y ON y.year = e.year WHERE e.id = OLD.entry_id) = 'CLOSED' BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END",
    "CREATE TRIGGER document_handling_delete_closed_year BEFORE DELETE ON document_handling FOR EACH ROW WHEN (SELECT y.state FROM journal_entry e JOIN fiscal_year y ON y.year = e.year WHERE e.id = OLD.entry_id) = 'CLOSED' BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END",
    "CREATE TRIGGER document_handling_no_replace_insert BEFORE INSERT ON document_handling FOR EACH ROW WHEN EXISTS (SELECT 1 FROM document_handling o WHERE o.rowid = NEW.rowid OR ((o.entry_id = NEW.entry_id))) BEGIN SELECT RAISE(ABORT, 'document_handling_already_exists'); END",
    "CREATE TRIGGER document_handling_no_replace_update BEFORE UPDATE ON document_handling FOR EACH ROW WHEN EXISTS (SELECT 1 FROM document_handling o WHERE o.rowid <> OLD.rowid AND ((o.entry_id = NEW.entry_id))) BEGIN SELECT RAISE(ABORT, 'document_handling_already_exists'); END",
)


def upgrade() -> None:
    op.create_table(
        "document_handling",
        sa.Column("entry_id", sa.Text(), nullable=False),
        sa.Column("handling", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "(handling = 'NONE') = (reason IS NOT NULL)",
            name=op.f("ck_document_handling_none_has_reason"),
        ),
        sa.CheckConstraint(
            "handling IN ('PAPER', 'NONE')", name=op.f("ck_document_handling_handling_is_known")
        ),
        sa.ForeignKeyConstraint(
            ["entry_id"], ["journal_entry.id"], name=op.f("fk_document_handling_entry_id")
        ),
        sa.PrimaryKeyConstraint("entry_id", name=op.f("pk_document_handling")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_document_link_journal_entry_id"),
        "document_link",
        ["journal_entry_id"],
        unique=False,
    )
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    raise NotImplementedError("戻すときは、バックアップから復元する")
