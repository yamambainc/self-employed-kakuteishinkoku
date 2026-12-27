"""按分の割合、固定資産、確認の答え、決算書の内訳、決算スナップショットの表を足す"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

RENAMED = (
    ("interim_tax_asset", "仮払金（消費税の中間納付）", "仮払金（中間納付）"),
    ("allowance_individual", "貸倒引当金繰入（個別評価）", "貸倒繰入（個別評価）"),
    ("allowance_collective", "貸倒引当金繰入（一括評価）", "貸倒繰入（一括評価）"),
)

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
    "CREATE TRIGGER apportionment_rule_overlap_insert BEFORE INSERT ON apportionment_rule FOR EACH ROW WHEN EXISTS (SELECT 1 FROM apportionment_rule o WHERE o.account_code = NEW.account_code AND o.partner_id IS NEW.partner_id AND o.id <> NEW.id AND o.valid_from <= NEW.valid_to AND NEW.valid_from <= o.valid_to) BEGIN SELECT RAISE(ABORT, 'apportionment_rule_overlap'); END",
    "CREATE TRIGGER apportionment_rule_overlap_update BEFORE UPDATE ON apportionment_rule FOR EACH ROW WHEN EXISTS (SELECT 1 FROM apportionment_rule o WHERE o.account_code = NEW.account_code AND o.partner_id IS NEW.partner_id AND o.id <> NEW.id AND o.valid_from <= NEW.valid_to AND NEW.valid_from <= o.valid_to) BEGIN SELECT RAISE(ABORT, 'apportionment_rule_overlap'); END",
    "CREATE TRIGGER fixed_asset_usage_overlap_insert BEFORE INSERT ON fixed_asset_usage FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fixed_asset_usage o WHERE o.asset_id = NEW.asset_id AND o.id <> NEW.id AND o.valid_from <= NEW.valid_to AND NEW.valid_from <= o.valid_to) BEGIN SELECT RAISE(ABORT, 'fixed_asset_usage_overlap'); END",
    "CREATE TRIGGER fixed_asset_usage_overlap_update BEFORE UPDATE ON fixed_asset_usage FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fixed_asset_usage o WHERE o.asset_id = NEW.asset_id AND o.id <> NEW.id AND o.valid_from <= NEW.valid_to AND NEW.valid_from <= o.valid_to) BEGIN SELECT RAISE(ABORT, 'fixed_asset_usage_overlap'); END",
    "CREATE TRIGGER fixed_asset_depreciated_is_fixed BEFORE UPDATE ON fixed_asset FOR EACH ROW WHEN (NEW.account_code IS NOT OLD.account_code OR NEW.asset_class IS NOT OLD.asset_class OR NEW.acquired_on IS NOT OLD.acquired_on OR NEW.service_started_on IS NOT OLD.service_started_on OR NEW.acquisition_amount IS NOT OLD.acquisition_amount OR NEW.treatment IS NOT OLD.treatment OR NEW.useful_life_years IS NOT OLD.useful_life_years OR NEW.private_use_reduction_amount IS NOT OLD.private_use_reduction_amount OR NEW.opening_year IS NOT OLD.opening_year OR NEW.opening_book_amount IS NOT OLD.opening_book_amount OR NEW.opening_revised_cost_amount IS NOT OLD.opening_revised_cost_amount OR NEW.voided_at IS NOT OLD.voided_at) AND EXISTS (SELECT 1 FROM depreciation d JOIN fiscal_year y ON y.year = d.year WHERE d.asset_id = OLD.id AND y.state = 'CLOSED') BEGIN SELECT RAISE(ABORT, 'asset_is_depreciated'); END",
    "CREATE TRIGGER fixed_asset_no_delete BEFORE DELETE ON fixed_asset FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'fixed_asset_is_not_deletable'); END",
    "CREATE TRIGGER fixed_asset_fixed_columns BEFORE UPDATE ON fixed_asset FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.created_at IS NOT OLD.created_at OR NEW.actor IS NOT OLD.actor BEGIN SELECT RAISE(ABORT, 'fixed_asset_is_fixed'); END",
    "CREATE TRIGGER fixed_asset_closed BEFORE UPDATE ON fixed_asset FOR EACH ROW WHEN OLD.voided_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'fixed_asset_is_closed'); END",
    "CREATE TRIGGER fixed_asset_disposal_no_delete BEFORE DELETE ON fixed_asset_disposal FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'fixed_asset_disposal_is_not_deletable'); END",
    "CREATE TRIGGER fixed_asset_disposal_fixed_columns BEFORE UPDATE ON fixed_asset_disposal FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.asset_id IS NOT OLD.asset_id OR NEW.kind IS NOT OLD.kind OR NEW.disposed_on IS NOT OLD.disposed_on OR NEW.proceeds_amount IS NOT OLD.proceeds_amount OR NEW.insurance_amount IS NOT OLD.insurance_amount OR NEW.expense_amount IS NOT OLD.expense_amount OR NEW.created_at IS NOT OLD.created_at OR NEW.actor IS NOT OLD.actor BEGIN SELECT RAISE(ABORT, 'fixed_asset_disposal_is_fixed'); END",
    "CREATE TRIGGER fixed_asset_disposal_closed BEFORE UPDATE ON fixed_asset_disposal FOR EACH ROW WHEN OLD.voided_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'fixed_asset_disposal_is_closed'); END",
    "CREATE TRIGGER fixed_asset_disposal_entry_no_update BEFORE UPDATE ON fixed_asset_disposal_entry FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'fixed_asset_disposal_entry_is_append_only'); END",
    "CREATE TRIGGER fixed_asset_disposal_entry_no_delete BEFORE DELETE ON fixed_asset_disposal_entry FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'fixed_asset_disposal_entry_is_append_only'); END",
    "CREATE TRIGGER depreciation_insert_closed_year BEFORE INSERT ON depreciation FOR EACH ROW WHEN (SELECT state FROM fiscal_year WHERE year = NEW.year) = 'CLOSED' BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END",
    "CREATE TRIGGER depreciation_update_closed_year BEFORE UPDATE ON depreciation FOR EACH ROW WHEN (SELECT state FROM fiscal_year WHERE year = OLD.year) = 'CLOSED' BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END",
    "CREATE TRIGGER depreciation_delete_closed_year BEFORE DELETE ON depreciation FOR EACH ROW WHEN (SELECT state FROM fiscal_year WHERE year = OLD.year) = 'CLOSED' BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END",
    "CREATE TRIGGER fixed_asset_optional_amount_insert_closed_year BEFORE INSERT ON fixed_asset_optional_amount FOR EACH ROW WHEN (SELECT state FROM fiscal_year WHERE year = NEW.year) = 'CLOSED' BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END",
    "CREATE TRIGGER fixed_asset_optional_amount_update_closed_year BEFORE UPDATE ON fixed_asset_optional_amount FOR EACH ROW WHEN (SELECT state FROM fiscal_year WHERE year = OLD.year) = 'CLOSED' BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END",
    "CREATE TRIGGER fixed_asset_optional_amount_delete_closed_year BEFORE DELETE ON fixed_asset_optional_amount FOR EACH ROW WHEN (SELECT state FROM fiscal_year WHERE year = OLD.year) = 'CLOSED' BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END",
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
    "CREATE TRIGGER apportionment_rule_no_replace_insert BEFORE INSERT ON apportionment_rule FOR EACH ROW WHEN EXISTS (SELECT 1 FROM apportionment_rule o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'apportionment_rule_already_exists'); END",
    "CREATE TRIGGER apportionment_rule_no_replace_update BEFORE UPDATE ON apportionment_rule FOR EACH ROW WHEN EXISTS (SELECT 1 FROM apportionment_rule o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'apportionment_rule_already_exists'); END",
    "CREATE TRIGGER fixed_asset_no_replace_insert BEFORE INSERT ON fixed_asset FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fixed_asset o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'fixed_asset_already_exists'); END",
    "CREATE TRIGGER fixed_asset_no_replace_update BEFORE UPDATE ON fixed_asset FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fixed_asset o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'fixed_asset_already_exists'); END",
    "CREATE TRIGGER fixed_asset_usage_no_replace_insert BEFORE INSERT ON fixed_asset_usage FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fixed_asset_usage o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'fixed_asset_usage_already_exists'); END",
    "CREATE TRIGGER fixed_asset_usage_no_replace_update BEFORE UPDATE ON fixed_asset_usage FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fixed_asset_usage o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'fixed_asset_usage_already_exists'); END",
    "CREATE TRIGGER fixed_asset_disposal_no_replace_insert BEFORE INSERT ON fixed_asset_disposal FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fixed_asset_disposal o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.asset_id = NEW.asset_id AND o.voided_at IS NULL AND NEW.voided_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'fixed_asset_disposal_already_exists'); END",
    "CREATE TRIGGER fixed_asset_disposal_no_replace_update BEFORE UPDATE ON fixed_asset_disposal FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fixed_asset_disposal o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.asset_id = NEW.asset_id AND o.voided_at IS NULL AND NEW.voided_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'fixed_asset_disposal_already_exists'); END",
    "CREATE TRIGGER fixed_asset_disposal_entry_no_replace_insert BEFORE INSERT ON fixed_asset_disposal_entry FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fixed_asset_disposal_entry o WHERE o.rowid = NEW.rowid OR ((o.journal_entry_id = NEW.journal_entry_id))) BEGIN SELECT RAISE(ABORT, 'fixed_asset_disposal_entry_already_exists'); END",
    "CREATE TRIGGER fixed_asset_disposal_entry_no_replace_update BEFORE UPDATE ON fixed_asset_disposal_entry FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fixed_asset_disposal_entry o WHERE o.rowid <> OLD.rowid AND ((o.journal_entry_id = NEW.journal_entry_id))) BEGIN SELECT RAISE(ABORT, 'fixed_asset_disposal_entry_already_exists'); END",
    "CREATE TRIGGER depreciation_no_replace_insert BEFORE INSERT ON depreciation FOR EACH ROW WHEN EXISTS (SELECT 1 FROM depreciation o WHERE o.rowid = NEW.rowid OR ((o.asset_id = NEW.asset_id AND o.year = NEW.year) OR (o.journal_entry_id = NEW.journal_entry_id))) BEGIN SELECT RAISE(ABORT, 'depreciation_already_exists'); END",
    "CREATE TRIGGER depreciation_no_replace_update BEFORE UPDATE ON depreciation FOR EACH ROW WHEN EXISTS (SELECT 1 FROM depreciation o WHERE o.rowid <> OLD.rowid AND ((o.asset_id = NEW.asset_id AND o.year = NEW.year) OR (o.journal_entry_id = NEW.journal_entry_id))) BEGIN SELECT RAISE(ABORT, 'depreciation_already_exists'); END",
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
        "fixed_asset",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("account_code", sa.Text(), nullable=False),
        sa.Column("asset_class", sa.Text(), nullable=False),
        sa.Column("acquired_on", sa.Text(), nullable=False),
        sa.Column("service_started_on", sa.Text(), nullable=False),
        sa.Column("acquisition_amount", sa.Integer(), nullable=False),
        sa.Column("treatment", sa.Text(), nullable=False),
        sa.Column("useful_life_years", sa.Integer(), nullable=True),
        sa.Column("useful_life_note", sa.Text(), nullable=True),
        sa.Column("is_rental", sa.Integer(), nullable=False),
        sa.Column("is_short_lived", sa.Integer(), nullable=False),
        sa.Column("acquisition_entry_id", sa.Text(), nullable=True),
        sa.Column("is_converted", sa.Integer(), nullable=False),
        sa.Column("private_use_reduction_amount", sa.Integer(), nullable=False),
        sa.Column("opening_year", sa.Integer(), nullable=True),
        sa.Column("opening_book_amount", sa.Integer(), nullable=True),
        sa.Column("opening_revised_cost_amount", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("voided_at", sa.Text(), nullable=True),
        sa.Column("void_reason", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "asset_class IN ('BUILDING', 'BUILDING_FIXTURES', 'STRUCTURE', 'MACHINERY', 'VEHICLE', 'TOOLS', 'INTANGIBLE', 'DEFERRED')",
            name=op.f("ck_fixed_asset_asset_class_is_known"),
        ),
        sa.CheckConstraint(
            "treatment IN ('EXPENSE', 'LUMP_SUM_3Y', 'SMALL_ASSET_SPECIAL', 'STRAIGHT_LINE', 'DECLINING_BALANCE', 'DEFERRED_EQUAL', 'DEFERRED_OPTIONAL')",
            name=op.f("ck_fixed_asset_treatment_is_known"),
        ),
        sa.CheckConstraint(
            "(opening_year IS NULL) = (opening_book_amount IS NULL)",
            name=op.f("ck_fixed_asset_opening_is_complete"),
        ),
        sa.CheckConstraint(
            "(voided_at IS NULL) = (void_reason IS NULL)",
            name=op.f("ck_fixed_asset_void_has_reason"),
        ),
        sa.CheckConstraint(
            "acquired_on <= service_started_on",
            name=op.f("ck_fixed_asset_service_follows_acquisition"),
        ),
        sa.CheckConstraint(
            "acquired_on IS NULL OR date(acquired_on) IS acquired_on",
            name=op.f("ck_fixed_asset_acquired_on_is_date"),
        ),
        sa.CheckConstraint(
            "acquisition_amount IS NULL OR acquisition_amount > 0",
            name=op.f("ck_fixed_asset_acquisition_amount_is_positive"),
        ),
        sa.CheckConstraint(
            "is_converted IN (0, 1)", name=op.f("ck_fixed_asset_is_converted_is_flag")
        ),
        sa.CheckConstraint("is_rental IN (0, 1)", name=op.f("ck_fixed_asset_is_rental_is_flag")),
        sa.CheckConstraint(
            "is_short_lived IN (0, 1)", name=op.f("ck_fixed_asset_is_short_lived_is_flag")
        ),
        sa.CheckConstraint(
            "quantity IS NULL OR quantity > 0", name=op.f("ck_fixed_asset_quantity_is_positive")
        ),
        sa.CheckConstraint(
            "service_started_on IS NULL OR date(service_started_on) IS service_started_on",
            name=op.f("ck_fixed_asset_service_started_on_is_date"),
        ),
        sa.ForeignKeyConstraint(
            ["account_code"], ["account.code"], name=op.f("fk_fixed_asset_account_code")
        ),
        sa.ForeignKeyConstraint(
            ["acquisition_entry_id"],
            ["journal_entry.id"],
            name=op.f("fk_fixed_asset_acquisition_entry_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fixed_asset")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_fixed_asset_acquisition_entry_id"),
        "fixed_asset",
        ["acquisition_entry_id"],
        unique=False,
    )
    op.create_table(
        "apportionment_rule",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("account_code", sa.Text(), nullable=False),
        sa.Column("partner_id", sa.Text(), nullable=True),
        sa.Column("business_num", sa.Integer(), nullable=False),
        sa.Column("business_den", sa.Integer(), nullable=False),
        sa.Column("timing", sa.Text(), nullable=False),
        sa.Column("basis_note", sa.Text(), nullable=False),
        sa.Column("valid_from", sa.Text(), nullable=False),
        sa.Column("valid_to", sa.Text(), server_default="9999-12-31", nullable=False),
        sa.CheckConstraint(
            "timing IN ('ENTRY', 'YEAR_END')", name=op.f("ck_apportionment_rule_timing_is_known")
        ),
        sa.CheckConstraint(
            "business_den > 0 AND business_num >= 0 AND business_num <= business_den",
            name=op.f("ck_apportionment_rule_ratio_is_part"),
        ),
        sa.CheckConstraint(
            "valid_from <= valid_to", name=op.f("ck_apportionment_rule_period_is_ordered")
        ),
        sa.CheckConstraint(
            "valid_from IS NULL OR date(valid_from) IS valid_from",
            name=op.f("ck_apportionment_rule_valid_from_is_date"),
        ),
        sa.CheckConstraint(
            "valid_to IS NULL OR date(valid_to) IS valid_to",
            name=op.f("ck_apportionment_rule_valid_to_is_date"),
        ),
        sa.ForeignKeyConstraint(
            ["account_code"], ["account.code"], name=op.f("fk_apportionment_rule_account_code")
        ),
        sa.ForeignKeyConstraint(
            ["partner_id"], ["partner.id"], name=op.f("fk_apportionment_rule_partner_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_apportionment_rule")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_apportionment_rule_account_code"),
        "apportionment_rule",
        ["account_code"],
        unique=False,
    )
    op.create_table(
        "depreciation",
        sa.Column("asset_id", sa.Text(), nullable=False),
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("opening_book_amount", sa.Integer(), nullable=False),
        sa.Column("base_amount", sa.Integer(), nullable=False),
        sa.Column("rate_num", sa.Integer(), nullable=True),
        sa.Column("rate_den", sa.Integer(), nullable=True),
        sa.Column("tax_rule_set_id", sa.Text(), nullable=True),
        sa.Column("revised_cost_amount", sa.Integer(), nullable=True),
        sa.Column("guarantee_amount", sa.Integer(), nullable=True),
        sa.Column("months", sa.Integer(), nullable=False),
        sa.Column("depreciation_amount", sa.Integer(), nullable=False),
        sa.Column("business_num", sa.Integer(), nullable=False),
        sa.Column("business_den", sa.Integer(), nullable=False),
        sa.Column("expense_amount", sa.Integer(), nullable=False),
        sa.Column("closing_book_amount", sa.Integer(), nullable=False),
        sa.Column("journal_entry_id", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "depreciation_amount >= expense_amount AND expense_amount >= 0",
            name=op.f("ck_depreciation_expense_is_part"),
        ),
        sa.CheckConstraint(
            "journal_entry_id IS NOT NULL OR depreciation_amount = 0",
            name=op.f("ck_depreciation_amount_has_entry"),
        ),
        sa.CheckConstraint(
            "opening_book_amount - depreciation_amount = closing_book_amount",
            name=op.f("ck_depreciation_book_is_reduced"),
        ),
        sa.ForeignKeyConstraint(
            ["asset_id"], ["fixed_asset.id"], name=op.f("fk_depreciation_asset_id")
        ),
        sa.ForeignKeyConstraint(
            ["journal_entry_id"],
            ["journal_entry.id"],
            name=op.f("fk_depreciation_journal_entry_id"),
        ),
        sa.ForeignKeyConstraint(
            ["tax_rule_set_id"], ["tax_rule_set.id"], name=op.f("fk_depreciation_tax_rule_set_id")
        ),
        sa.ForeignKeyConstraint(["year"], ["fiscal_year.year"], name=op.f("fk_depreciation_year")),
        sa.PrimaryKeyConstraint("asset_id", "year", name=op.f("pk_depreciation")),
        sa.UniqueConstraint("journal_entry_id", name=op.f("uq_depreciation_journal_entry_id")),
        sqlite_strict=True,
    )
    op.create_table(
        "fixed_asset_disposal",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("asset_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("disposed_on", sa.Text(), nullable=False),
        sa.Column("proceeds_amount", sa.Integer(), nullable=False),
        sa.Column("insurance_amount", sa.Integer(), nullable=False),
        sa.Column("expense_amount", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("voided_at", sa.Text(), nullable=True),
        sa.Column("void_reason", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('RETIRED', 'SOLD', 'PRIVATE_USE')",
            name=op.f("ck_fixed_asset_disposal_kind_is_known"),
        ),
        sa.CheckConstraint(
            "(voided_at IS NULL) = (void_reason IS NULL)",
            name=op.f("ck_fixed_asset_disposal_void_has_reason"),
        ),
        sa.CheckConstraint(
            "disposed_on IS NULL OR date(disposed_on) IS disposed_on",
            name=op.f("ck_fixed_asset_disposal_disposed_on_is_date"),
        ),
        sa.CheckConstraint(
            "min(proceeds_amount, insurance_amount, expense_amount) >= 0",
            name=op.f("ck_fixed_asset_disposal_amounts_are_not_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["asset_id"], ["fixed_asset.id"], name=op.f("fk_fixed_asset_disposal_asset_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fixed_asset_disposal")),
        sqlite_strict=True,
    )
    op.create_index(
        "uq_fixed_asset_disposal_active_asset",
        "fixed_asset_disposal",
        ["asset_id"],
        unique=True,
        sqlite_where=sa.text("voided_at IS NULL"),
    )
    op.create_table(
        "fixed_asset_optional_amount",
        sa.Column("asset_id", sa.Text(), nullable=False),
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "amount >= 0", name=op.f("ck_fixed_asset_optional_amount_amount_is_not_negative")
        ),
        sa.ForeignKeyConstraint(
            ["asset_id"], ["fixed_asset.id"], name=op.f("fk_fixed_asset_optional_amount_asset_id")
        ),
        sa.ForeignKeyConstraint(
            ["year"], ["fiscal_year.year"], name=op.f("fk_fixed_asset_optional_amount_year")
        ),
        sa.PrimaryKeyConstraint("asset_id", "year", name=op.f("pk_fixed_asset_optional_amount")),
        sqlite_strict=True,
    )
    op.create_table(
        "fixed_asset_usage",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("asset_id", sa.Text(), nullable=False),
        sa.Column("business_num", sa.Integer(), nullable=False),
        sa.Column("business_den", sa.Integer(), nullable=False),
        sa.Column("valid_from", sa.Text(), nullable=False),
        sa.Column("valid_to", sa.Text(), server_default="9999-12-31", nullable=False),
        sa.CheckConstraint(
            "business_den > 0 AND business_num >= 0 AND business_num <= business_den",
            name=op.f("ck_fixed_asset_usage_ratio_is_part"),
        ),
        sa.CheckConstraint(
            "valid_from <= valid_to", name=op.f("ck_fixed_asset_usage_period_is_ordered")
        ),
        sa.CheckConstraint(
            "valid_from IS NULL OR date(valid_from) IS valid_from",
            name=op.f("ck_fixed_asset_usage_valid_from_is_date"),
        ),
        sa.CheckConstraint(
            "valid_to IS NULL OR date(valid_to) IS valid_to",
            name=op.f("ck_fixed_asset_usage_valid_to_is_date"),
        ),
        sa.ForeignKeyConstraint(
            ["asset_id"], ["fixed_asset.id"], name=op.f("fk_fixed_asset_usage_asset_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fixed_asset_usage")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_fixed_asset_usage_asset_id"), "fixed_asset_usage", ["asset_id"], unique=False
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
    op.create_table(
        "fixed_asset_disposal_entry",
        sa.Column("journal_entry_id", sa.Text(), nullable=False),
        sa.Column("disposal_id", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["disposal_id"],
            ["fixed_asset_disposal.id"],
            name=op.f("fk_fixed_asset_disposal_entry_disposal_id"),
        ),
        sa.ForeignKeyConstraint(
            ["journal_entry_id"],
            ["journal_entry.id"],
            name=op.f("fk_fixed_asset_disposal_entry_journal_entry_id"),
        ),
        sa.PrimaryKeyConstraint("journal_entry_id", name=op.f("pk_fixed_asset_disposal_entry")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_fixed_asset_disposal_entry_disposal_id"),
        "fixed_asset_disposal_entry",
        ["disposal_id"],
        unique=False,
    )
    for code, old, new in RENAMED:
        # 決算書に書ける長さにする。利用者が変えた名前は、そのままにする
        op.execute(
            sa.text("UPDATE account SET name = :new WHERE code = :code AND name = :old").bindparams(
                code=code, old=old, new=new
            )
        )
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    raise NotImplementedError("戻すときは、バックアップから復元する")
