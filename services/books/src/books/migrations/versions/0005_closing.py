"""確認の答え、決算書の内訳、決算スナップショットの表を足す"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

# トリガーとビュー。後の版で定義が変わっても、この版の内容を保つために、文字列のまま置く
STATEMENTS = (
    "CREATE TRIGGER source_balance_confirmation_no_update BEFORE UPDATE ON source_balance_confirmation FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'source_balance_confirmation_is_append_only'); END",
    "CREATE TRIGGER source_balance_confirmation_no_delete BEFORE DELETE ON source_balance_confirmation FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'source_balance_confirmation_is_append_only'); END",
    "CREATE TRIGGER fiscal_year_confirmation_no_delete BEFORE DELETE ON fiscal_year_confirmation FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'fiscal_year_confirmation_is_not_deletable'); END",
    "CREATE TRIGGER fiscal_year_confirmation_fixed_columns BEFORE UPDATE ON fiscal_year_confirmation FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.year IS NOT OLD.year OR NEW.code IS NOT OLD.code OR NEW.answer IS NOT OLD.answer OR NEW.confirmed_at IS NOT OLD.confirmed_at OR NEW.actor IS NOT OLD.actor BEGIN SELECT RAISE(ABORT, 'fiscal_year_confirmation_is_fixed'); END",
    "CREATE TRIGGER fiscal_year_confirmation_closed BEFORE UPDATE ON fiscal_year_confirmation FOR EACH ROW WHEN OLD.invalidated_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'fiscal_year_confirmation_is_closed'); END",
    "CREATE TRIGGER fiscal_year_confirmation_insert_closed_year BEFORE INSERT ON fiscal_year_confirmation FOR EACH ROW WHEN (SELECT state FROM fiscal_year WHERE year = NEW.year) = 'CLOSED' BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END",
    "CREATE TRIGGER fiscal_year_confirmation_update_closed_year BEFORE UPDATE ON fiscal_year_confirmation FOR EACH ROW WHEN (SELECT state FROM fiscal_year WHERE year = OLD.year) = 'CLOSED' BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END",
    "CREATE TRIGGER statement_detail_insert_closed_year BEFORE INSERT ON statement_detail FOR EACH ROW WHEN (SELECT state FROM fiscal_year WHERE year = NEW.year) = 'CLOSED' BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END",
    "CREATE TRIGGER statement_detail_update_closed_year BEFORE UPDATE ON statement_detail FOR EACH ROW WHEN (SELECT state FROM fiscal_year WHERE year = OLD.year) = 'CLOSED' BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END",
    "CREATE TRIGGER statement_detail_delete_closed_year BEFORE DELETE ON statement_detail FOR EACH ROW WHEN (SELECT state FROM fiscal_year WHERE year = OLD.year) = 'CLOSED' BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END",
    "CREATE TRIGGER closing_snapshot_no_delete BEFORE DELETE ON closing_snapshot FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'closing_snapshot_is_not_deletable'); END",
    "CREATE TRIGGER closing_snapshot_fixed_columns BEFORE UPDATE ON closing_snapshot FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.year IS NOT OLD.year OR NEW.revision IS NOT OLD.revision OR NEW.contract_version IS NOT OLD.contract_version OR NEW.content IS NOT OLD.content OR NEW.content_sha256 IS NOT OLD.content_sha256 OR NEW.created_at IS NOT OLD.created_at OR NEW.actor IS NOT OLD.actor BEGIN SELECT RAISE(ABORT, 'closing_snapshot_is_fixed'); END",
    "CREATE TRIGGER closing_snapshot_closed BEFORE UPDATE ON closing_snapshot FOR EACH ROW WHEN OLD.withdrawn_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'closing_snapshot_is_closed'); END",
    "CREATE TRIGGER closing_ledger_no_update BEFORE UPDATE ON closing_ledger FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'closing_ledger_is_append_only'); END",
    "CREATE TRIGGER closing_ledger_no_delete BEFORE DELETE ON closing_ledger FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'closing_ledger_is_append_only'); END",
    "CREATE TRIGGER fiscal_year_close_has_snapshot BEFORE UPDATE ON fiscal_year FOR EACH ROW WHEN NEW.state = 'CLOSED' AND NOT EXISTS (SELECT 1 FROM closing_snapshot s WHERE s.year = NEW.year AND s.withdrawn_at IS NULL) BEGIN SELECT RAISE(ABORT, 'closing_snapshot_is_missing'); END",
    "CREATE TRIGGER fiscal_year_reopen_withdraws_snapshot BEFORE UPDATE ON fiscal_year FOR EACH ROW WHEN NEW.state = 'OPEN' AND EXISTS (SELECT 1 FROM closing_snapshot s WHERE s.year = NEW.year AND s.withdrawn_at IS NULL) BEGIN SELECT RAISE(ABORT, 'closing_snapshot_is_current'); END",
    "CREATE TRIGGER fiscal_year_confirmation_no_replace_insert BEFORE INSERT ON fiscal_year_confirmation FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fiscal_year_confirmation o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.year = NEW.year AND o.code = NEW.code AND o.invalidated_at IS NULL AND NEW.invalidated_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'fiscal_year_confirmation_already_exists'); END",
    "CREATE TRIGGER fiscal_year_confirmation_no_replace_update BEFORE UPDATE ON fiscal_year_confirmation FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fiscal_year_confirmation o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.year = NEW.year AND o.code = NEW.code AND o.invalidated_at IS NULL AND NEW.invalidated_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'fiscal_year_confirmation_already_exists'); END",
    "CREATE TRIGGER source_balance_confirmation_no_replace_insert BEFORE INSERT ON source_balance_confirmation FOR EACH ROW WHEN EXISTS (SELECT 1 FROM source_balance_confirmation o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'source_balance_confirmation_already_exists'); END",
    "CREATE TRIGGER source_balance_confirmation_no_replace_update BEFORE UPDATE ON source_balance_confirmation FOR EACH ROW WHEN EXISTS (SELECT 1 FROM source_balance_confirmation o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'source_balance_confirmation_already_exists'); END",
    "CREATE TRIGGER statement_detail_no_replace_insert BEFORE INSERT ON statement_detail FOR EACH ROW WHEN EXISTS (SELECT 1 FROM statement_detail o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.year = NEW.year AND o.kind = 'BAD_DEBT_ALLOWANCE' AND NEW.kind = 'BAD_DEBT_ALLOWANCE'))) BEGIN SELECT RAISE(ABORT, 'statement_detail_already_exists'); END",
    "CREATE TRIGGER statement_detail_no_replace_update BEFORE UPDATE ON statement_detail FOR EACH ROW WHEN EXISTS (SELECT 1 FROM statement_detail o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.year = NEW.year AND o.kind = 'BAD_DEBT_ALLOWANCE' AND NEW.kind = 'BAD_DEBT_ALLOWANCE'))) BEGIN SELECT RAISE(ABORT, 'statement_detail_already_exists'); END",
    "CREATE TRIGGER closing_snapshot_no_replace_insert BEFORE INSERT ON closing_snapshot FOR EACH ROW WHEN EXISTS (SELECT 1 FROM closing_snapshot o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.year = NEW.year AND o.revision = NEW.revision) OR (o.year = NEW.year AND o.withdrawn_at IS NULL AND NEW.withdrawn_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'closing_snapshot_already_exists'); END",
    "CREATE TRIGGER closing_snapshot_no_replace_update BEFORE UPDATE ON closing_snapshot FOR EACH ROW WHEN EXISTS (SELECT 1 FROM closing_snapshot o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.year = NEW.year AND o.revision = NEW.revision) OR (o.year = NEW.year AND o.withdrawn_at IS NULL AND NEW.withdrawn_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'closing_snapshot_already_exists'); END",
    "CREATE TRIGGER closing_ledger_no_replace_insert BEFORE INSERT ON closing_ledger FOR EACH ROW WHEN EXISTS (SELECT 1 FROM closing_ledger o WHERE o.rowid = NEW.rowid OR ((o.snapshot_id = NEW.snapshot_id AND o.name = NEW.name AND o.format = NEW.format))) BEGIN SELECT RAISE(ABORT, 'closing_ledger_already_exists'); END",
    "CREATE TRIGGER closing_ledger_no_replace_update BEFORE UPDATE ON closing_ledger FOR EACH ROW WHEN EXISTS (SELECT 1 FROM closing_ledger o WHERE o.rowid <> OLD.rowid AND ((o.snapshot_id = NEW.snapshot_id AND o.name = NEW.name AND o.format = NEW.format))) BEGIN SELECT RAISE(ABORT, 'closing_ledger_already_exists'); END",
)


def upgrade() -> None:
    op.create_table(
        "closing_snapshot",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("contract_version", sa.Text(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("content_sha256", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("withdrawn_at", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["year"], ["fiscal_year.year"], name=op.f("fk_closing_snapshot_year")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_closing_snapshot")),
        sa.UniqueConstraint("year", "revision", name=op.f("uq_closing_snapshot_year_revision")),
        sqlite_strict=True,
    )
    op.create_index(
        "uq_closing_snapshot_current",
        "closing_snapshot",
        ["year"],
        unique=True,
        sqlite_where=sa.text("withdrawn_at IS NULL"),
    )
    op.create_table(
        "fiscal_year_confirmation",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("confirmed_at", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("invalidated_at", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(code = 'OTHER_TAXABLE_SALES') = (answer IN ('NONE', 'EXISTS'))",
            name=op.f("ck_fiscal_year_confirmation_answer_fits_code"),
        ),
        sa.CheckConstraint(
            "answer IN ('YES', 'NO', 'NONE', 'EXISTS')",
            name=op.f("ck_fiscal_year_confirmation_answer_is_known"),
        ),
        sa.CheckConstraint(
            "code IN ('COPIED_SETTINGS', 'PRIOR_TAXABLE_PERIOD', 'OTHER_TAXABLE_SALES', 'BLUE_RETURN_APPROVAL', 'CONSUMPTION_TAX_NOTICE')",
            name=op.f("ck_fiscal_year_confirmation_code_is_known"),
        ),
        sa.ForeignKeyConstraint(
            ["year"], ["fiscal_year.year"], name=op.f("fk_fiscal_year_confirmation_year")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fiscal_year_confirmation")),
        sqlite_strict=True,
    )
    op.create_index(
        "uq_fiscal_year_confirmation_active",
        "fiscal_year_confirmation",
        ["year", "code"],
        unique=True,
        sqlite_where=sa.text("invalidated_at IS NULL"),
    )
    op.create_table(
        "source_balance_confirmation",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("covered_from", sa.Text(), nullable=False),
        sa.Column("as_of", sa.Text(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("confirmed_at", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "as_of IS NULL OR date(as_of) IS as_of",
            name=op.f("ck_source_balance_confirmation_as_of_is_date"),
        ),
        sa.CheckConstraint(
            "covered_from <= as_of", name=op.f("ck_source_balance_confirmation_period_is_ordered")
        ),
        sa.CheckConstraint(
            "covered_from IS NULL OR date(covered_from) IS covered_from",
            name=op.f("ck_source_balance_confirmation_covered_from_is_date"),
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["import_source.id"],
            name=op.f("fk_source_balance_confirmation_source_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_balance_confirmation")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_source_balance_confirmation_source_id_as_of"),
        "source_balance_confirmation",
        ["source_id", "as_of"],
        unique=False,
    )
    op.create_table(
        "statement_detail",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("partner_id", sa.Text(), nullable=True),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("expense_amount", sa.Integer(), nullable=False),
        sa.Column("detail_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "kind IN ('WAGE', 'RENT', 'INTEREST', 'PROFESSIONAL_FEE', 'BAD_DEBT_ALLOWANCE')",
            name=op.f("ck_statement_detail_kind_is_known"),
        ),
        sa.CheckConstraint(
            "amount >= 0 AND expense_amount >= 0",
            name=op.f("ck_statement_detail_amounts_are_not_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["partner_id"], ["partner.id"], name=op.f("fk_statement_detail_partner_id")
        ),
        sa.ForeignKeyConstraint(
            ["year"], ["fiscal_year.year"], name=op.f("fk_statement_detail_year")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_statement_detail")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_statement_detail_year_kind"), "statement_detail", ["year", "kind"], unique=False
    )
    op.create_index(
        "uq_statement_detail_allowance",
        "statement_detail",
        ["year"],
        unique=True,
        sqlite_where=sa.text("kind = 'BAD_DEBT_ALLOWANCE'"),
    )
    op.create_table(
        "closing_ledger",
        sa.Column("snapshot_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("format", sa.Text(), nullable=False),
        sa.Column("document_id", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "format IN ('pdf', 'csv')", name=op.f("ck_closing_ledger_format_is_known")
        ),
        sa.CheckConstraint(
            "name IN ('journal', 'ledger', 'receivable-ledger', 'fixed-asset-register')",
            name=op.f("ck_closing_ledger_name_is_known"),
        ),
        sa.ForeignKeyConstraint(
            ["document_id"], ["document.id"], name=op.f("fk_closing_ledger_document_id")
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id"], ["closing_snapshot.id"], name=op.f("fk_closing_ledger_snapshot_id")
        ),
        sa.PrimaryKeyConstraint("snapshot_id", "name", "format", name=op.f("pk_closing_ledger")),
        sqlite_strict=True,
    )
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    raise NotImplementedError("戻すときは、バックアップから復元する")
