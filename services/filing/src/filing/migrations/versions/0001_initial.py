"""申告サービスの最初のスキーマ"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

# トリガーとビュー。後の版で定義が変わっても、この版の内容を保つために、文字列のまま置く
STATEMENTS = (
    "CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'audit_log_is_append_only'); END",
    "CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'audit_log_is_append_only'); END",
    "CREATE TRIGGER audit_log_no_replace_insert BEFORE INSERT ON audit_log FOR EACH ROW WHEN EXISTS (SELECT 1 FROM audit_log o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'audit_log_already_exists'); END",
    "CREATE TRIGGER audit_log_no_replace_update BEFORE UPDATE ON audit_log FOR EACH ROW WHEN EXISTS (SELECT 1 FROM audit_log o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'audit_log_already_exists'); END",
    "CREATE TRIGGER document_no_replace_insert BEFORE INSERT ON document FOR EACH ROW WHEN EXISTS (SELECT 1 FROM document o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.sha256 = NEW.sha256 AND o.kind = 'IMPORT_FILE' AND NEW.kind = 'IMPORT_FILE'))) BEGIN SELECT RAISE(ABORT, 'document_already_exists'); END",
    "CREATE TRIGGER document_no_replace_update BEFORE UPDATE ON document FOR EACH ROW WHEN EXISTS (SELECT 1 FROM document o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.sha256 = NEW.sha256 AND o.kind = 'IMPORT_FILE' AND NEW.kind = 'IMPORT_FILE'))) BEGIN SELECT RAISE(ABORT, 'document_already_exists'); END",
    "CREATE TRIGGER document_no_delete BEFORE DELETE ON document FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'document_is_not_deletable'); END",
    "CREATE TRIGGER document_fixed_columns BEFORE UPDATE ON document FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.object_key IS NOT OLD.object_key OR NEW.sha256 IS NOT OLD.sha256 OR NEW.file_name IS NOT OLD.file_name OR NEW.media_type IS NOT OLD.media_type OR NEW.byte_size IS NOT OLD.byte_size OR NEW.kind IS NOT OLD.kind OR NEW.received_as IS NOT OLD.received_as OR NEW.created_at IS NOT OLD.created_at OR NEW.actor IS NOT OLD.actor BEGIN SELECT RAISE(ABORT, 'document_is_fixed'); END",
    "CREATE TRIGGER document_void_is_final BEFORE UPDATE ON document FOR EACH ROW WHEN OLD.voided_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'document_is_voided'); END",
    "CREATE TRIGGER tax_rule_set_no_overlap_insert\nBEFORE INSERT ON tax_rule_set\nWHEN EXISTS (\n  SELECT 1 FROM tax_rule_set\n  WHERE rule_code = NEW.rule_code\n    AND id <> NEW.id\n    AND valid_from <= NEW.valid_to\n    AND NEW.valid_from <= valid_to\n)\nBEGIN\n  SELECT RAISE(ABORT, 'tax_rule_set: overlapping period');\nEND",
    "CREATE TRIGGER tax_rule_set_no_overlap_update\nBEFORE UPDATE ON tax_rule_set\nWHEN EXISTS (\n  SELECT 1 FROM tax_rule_set\n  WHERE rule_code = NEW.rule_code\n    AND id <> OLD.id\n    AND valid_from <= NEW.valid_to\n    AND NEW.valid_from <= valid_to\n)\nBEGIN\n  SELECT RAISE(ABORT, 'tax_rule_set: overlapping period');\nEND",
    "CREATE TRIGGER filing_year_setting_insert_finalized BEFORE INSERT ON filing_year_setting FOR EACH ROW WHEN (SELECT state FROM filing_year WHERE year = NEW.year) = 'FINALIZED' BEGIN SELECT RAISE(ABORT, 'filing_is_finalized'); END",
    "CREATE TRIGGER filing_year_setting_update_finalized BEFORE UPDATE ON filing_year_setting FOR EACH ROW WHEN (SELECT state FROM filing_year WHERE year = OLD.year) = 'FINALIZED' OR (SELECT state FROM filing_year WHERE year = NEW.year) = 'FINALIZED' BEGIN SELECT RAISE(ABORT, 'filing_is_finalized'); END",
    "CREATE TRIGGER filing_year_setting_delete_finalized BEFORE DELETE ON filing_year_setting FOR EACH ROW WHEN (SELECT state FROM filing_year WHERE year = OLD.year) = 'FINALIZED' BEGIN SELECT RAISE(ABORT, 'filing_is_finalized'); END",
    "CREATE TRIGGER filing_year_income_kind_insert_finalized BEFORE INSERT ON filing_year_income_kind FOR EACH ROW WHEN (SELECT state FROM filing_year WHERE year = NEW.year) = 'FINALIZED' BEGIN SELECT RAISE(ABORT, 'filing_is_finalized'); END",
    "CREATE TRIGGER filing_year_income_kind_update_finalized BEFORE UPDATE ON filing_year_income_kind FOR EACH ROW WHEN (SELECT state FROM filing_year WHERE year = OLD.year) = 'FINALIZED' OR (SELECT state FROM filing_year WHERE year = NEW.year) = 'FINALIZED' BEGIN SELECT RAISE(ABORT, 'filing_is_finalized'); END",
    "CREATE TRIGGER filing_year_income_kind_delete_finalized BEFORE DELETE ON filing_year_income_kind FOR EACH ROW WHEN (SELECT state FROM filing_year WHERE year = OLD.year) = 'FINALIZED' BEGIN SELECT RAISE(ABORT, 'filing_is_finalized'); END",
    "CREATE TRIGGER filing_year_confirmation_insert_finalized BEFORE INSERT ON filing_year_confirmation FOR EACH ROW WHEN (SELECT state FROM filing_year WHERE year = NEW.year) = 'FINALIZED' BEGIN SELECT RAISE(ABORT, 'filing_is_finalized'); END",
    "CREATE TRIGGER filing_year_confirmation_update_finalized BEFORE UPDATE ON filing_year_confirmation FOR EACH ROW WHEN (SELECT state FROM filing_year WHERE year = OLD.year) = 'FINALIZED' OR (SELECT state FROM filing_year WHERE year = NEW.year) = 'FINALIZED' BEGIN SELECT RAISE(ABORT, 'filing_is_finalized'); END",
    "CREATE TRIGGER filing_year_confirmation_delete_finalized BEFORE DELETE ON filing_year_confirmation FOR EACH ROW WHEN (SELECT state FROM filing_year WHERE year = OLD.year) = 'FINALIZED' BEGIN SELECT RAISE(ABORT, 'filing_is_finalized'); END",
    "CREATE TRIGGER filing_input_insert_finalized BEFORE INSERT ON filing_input FOR EACH ROW WHEN (SELECT state FROM filing_year WHERE year = NEW.year) = 'FINALIZED' BEGIN SELECT RAISE(ABORT, 'filing_is_finalized'); END",
    "CREATE TRIGGER filing_input_update_finalized BEFORE UPDATE ON filing_input FOR EACH ROW WHEN (SELECT state FROM filing_year WHERE year = OLD.year) = 'FINALIZED' OR (SELECT state FROM filing_year WHERE year = NEW.year) = 'FINALIZED' BEGIN SELECT RAISE(ABORT, 'filing_is_finalized'); END",
    "CREATE TRIGGER filing_input_delete_finalized BEFORE DELETE ON filing_input FOR EACH ROW WHEN (SELECT state FROM filing_year WHERE year = OLD.year) = 'FINALIZED' BEGIN SELECT RAISE(ABORT, 'filing_is_finalized'); END",
    "CREATE TRIGGER filing_year_fixed_columns BEFORE UPDATE ON filing_year FOR EACH ROW WHEN NEW.year IS NOT OLD.year BEGIN SELECT RAISE(ABORT, 'filing_year_is_fixed'); END",
    "CREATE TRIGGER filing_year_no_delete BEFORE DELETE ON filing_year FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'filing_year_is_not_deletable'); END",
    "CREATE TRIGGER filing_year_import_exists BEFORE UPDATE ON filing_year FOR EACH ROW WHEN NEW.active_import_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM closing_import i WHERE i.id = NEW.active_import_id AND i.year = NEW.year) BEGIN SELECT RAISE(ABORT, 'closing_import_is_missing'); END",
    "CREATE TRIGGER filing_year_finalize_needs_final BEFORE UPDATE ON filing_year FOR EACH ROW WHEN NEW.state = 'FINALIZED' AND NOT EXISTS (SELECT 1 FROM closing_import i WHERE i.id = NEW.active_import_id AND i.kind = 'FINAL') BEGIN SELECT RAISE(ABORT, 'closing_is_not_final'); END",
    "CREATE TRIGGER filing_year_finalized_import BEFORE UPDATE ON filing_year FOR EACH ROW WHEN OLD.state = 'FINALIZED' AND NEW.state = 'FINALIZED' AND NEW.active_import_id IS NOT OLD.active_import_id BEGIN SELECT RAISE(ABORT, 'filing_is_finalized'); END",
    "CREATE TRIGGER closing_import_no_update BEFORE UPDATE ON closing_import FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'closing_import_is_append_only'); END",
    "CREATE TRIGGER closing_import_no_delete BEFORE DELETE ON closing_import FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'closing_import_is_append_only'); END",
    "CREATE TRIGGER calculation_run_no_update BEFORE UPDATE ON calculation_run FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'calculation_run_is_append_only'); END",
    "CREATE TRIGGER calculation_run_no_delete BEFORE DELETE ON calculation_run FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'calculation_run_is_append_only'); END",
    "CREATE TRIGGER calculation_run_needs_final BEFORE INSERT ON calculation_run FOR EACH ROW WHEN (SELECT kind FROM closing_import WHERE id = NEW.closing_import_id) <> 'FINAL' BEGIN SELECT RAISE(ABORT, 'closing_is_not_final'); END",
    "CREATE TRIGGER filing_year_event_no_update BEFORE UPDATE ON filing_year_event FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'filing_year_event_is_append_only'); END",
    "CREATE TRIGGER filing_year_event_no_delete BEFORE DELETE ON filing_year_event FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'filing_year_event_is_append_only'); END",
    "CREATE TRIGGER generated_report_no_update BEFORE UPDATE ON generated_report FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'generated_report_is_append_only'); END",
    "CREATE TRIGGER generated_report_no_delete BEFORE DELETE ON generated_report FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'generated_report_is_append_only'); END",
    "CREATE TRIGGER filing_year_confirmation_no_delete BEFORE DELETE ON filing_year_confirmation FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'filing_year_confirmation_is_not_deletable'); END",
    "CREATE TRIGGER filing_year_confirmation_fixed_columns BEFORE UPDATE ON filing_year_confirmation FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.year IS NOT OLD.year OR NEW.code IS NOT OLD.code OR NEW.answer IS NOT OLD.answer OR NEW.confirmed_at IS NOT OLD.confirmed_at OR NEW.actor IS NOT OLD.actor BEGIN SELECT RAISE(ABORT, 'filing_year_confirmation_is_fixed'); END",
    "CREATE TRIGGER filing_year_confirmation_closed BEFORE UPDATE ON filing_year_confirmation FOR EACH ROW WHEN OLD.invalidated_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'filing_year_confirmation_is_closed'); END",
    "CREATE TRIGGER loss_carryover_no_delete BEFORE DELETE ON loss_carryover FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'loss_carryover_is_not_deletable'); END",
    "CREATE TRIGGER loss_carryover_fixed_columns BEFORE UPDATE ON loss_carryover FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.origin_year IS NOT OLD.origin_year OR NEW.kind IS NOT OLD.kind OR NEW.origin_return_type IS NOT OLD.origin_return_type OR NEW.amount IS NOT OLD.amount OR NEW.source IS NOT OLD.source OR NEW.calculation_run_id IS NOT OLD.calculation_run_id OR NEW.created_at IS NOT OLD.created_at OR NEW.actor IS NOT OLD.actor BEGIN SELECT RAISE(ABORT, 'loss_carryover_is_fixed'); END",
    "CREATE TRIGGER loss_carryover_closed BEFORE UPDATE ON loss_carryover FOR EACH ROW WHEN OLD.voided_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'loss_carryover_is_closed'); END",
    "CREATE TRIGGER loss_carryover_usage_no_delete BEFORE DELETE ON loss_carryover_usage FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'loss_carryover_usage_is_not_deletable'); END",
    "CREATE TRIGGER loss_carryover_usage_fixed_columns BEFORE UPDATE ON loss_carryover_usage FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.loss_carryover_id IS NOT OLD.loss_carryover_id OR NEW.used_year IS NOT OLD.used_year OR NEW.amount IS NOT OLD.amount OR NEW.calculation_run_id IS NOT OLD.calculation_run_id BEGIN SELECT RAISE(ABORT, 'loss_carryover_usage_is_fixed'); END",
    "CREATE TRIGGER loss_carryover_usage_closed BEFORE UPDATE ON loss_carryover_usage FOR EACH ROW WHEN OLD.voided_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'loss_carryover_usage_is_closed'); END",
    "CREATE TRIGGER loss_carryover_usage_within_amount BEFORE INSERT ON loss_carryover_usage FOR EACH ROW WHEN NOT EXISTS (SELECT 1 FROM loss_carryover l WHERE l.id = NEW.loss_carryover_id AND l.voided_at IS NULL AND (SELECT coalesce(sum(u.amount), 0) FROM loss_carryover_usage u WHERE u.loss_carryover_id = l.id AND u.voided_at IS NULL) + NEW.amount <= l.amount) BEGIN SELECT RAISE(ABORT, 'loss_is_used_up'); END",
    "CREATE TRIGGER loss_carryover_used_is_kept BEFORE UPDATE ON loss_carryover FOR EACH ROW WHEN NEW.voided_at IS NOT NULL AND (SELECT coalesce(sum(u.amount), 0) FROM loss_carryover_usage u WHERE u.loss_carryover_id = OLD.id AND u.voided_at IS NULL) > 0 BEGIN SELECT RAISE(ABORT, 'loss_is_used'); END",
    "CREATE TRIGGER document_link_no_delete BEFORE DELETE ON document_link FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'document_link_is_not_deletable'); END",
    "CREATE TRIGGER document_link_fixed_columns BEFORE UPDATE ON document_link FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.document_id IS NOT OLD.document_id OR NEW.filing_input_id IS NOT OLD.filing_input_id OR NEW.loss_carryover_id IS NOT OLD.loss_carryover_id OR NEW.linked_at IS NOT OLD.linked_at OR NEW.linked_by IS NOT OLD.linked_by BEGIN SELECT RAISE(ABORT, 'document_link_is_fixed'); END",
    "CREATE TRIGGER document_link_closed BEFORE UPDATE ON document_link FOR EACH ROW WHEN OLD.unlinked_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'document_link_is_closed'); END",
    "CREATE TRIGGER filing_year_no_replace_insert BEFORE INSERT ON filing_year FOR EACH ROW WHEN EXISTS (SELECT 1 FROM filing_year o WHERE o.rowid = NEW.rowid OR ((o.year = NEW.year))) BEGIN SELECT RAISE(ABORT, 'filing_year_already_exists'); END",
    "CREATE TRIGGER filing_year_no_replace_update BEFORE UPDATE ON filing_year FOR EACH ROW WHEN EXISTS (SELECT 1 FROM filing_year o WHERE o.rowid <> OLD.rowid AND ((o.year = NEW.year))) BEGIN SELECT RAISE(ABORT, 'filing_year_already_exists'); END",
    "CREATE TRIGGER filing_year_setting_no_replace_insert BEFORE INSERT ON filing_year_setting FOR EACH ROW WHEN EXISTS (SELECT 1 FROM filing_year_setting o WHERE o.rowid = NEW.rowid OR ((o.year = NEW.year))) BEGIN SELECT RAISE(ABORT, 'filing_year_setting_already_exists'); END",
    "CREATE TRIGGER filing_year_setting_no_replace_update BEFORE UPDATE ON filing_year_setting FOR EACH ROW WHEN EXISTS (SELECT 1 FROM filing_year_setting o WHERE o.rowid <> OLD.rowid AND ((o.year = NEW.year))) BEGIN SELECT RAISE(ABORT, 'filing_year_setting_already_exists'); END",
    "CREATE TRIGGER filing_year_income_kind_no_replace_insert BEFORE INSERT ON filing_year_income_kind FOR EACH ROW WHEN EXISTS (SELECT 1 FROM filing_year_income_kind o WHERE o.rowid = NEW.rowid OR ((o.year = NEW.year AND o.kind = NEW.kind))) BEGIN SELECT RAISE(ABORT, 'filing_year_income_kind_already_exists'); END",
    "CREATE TRIGGER filing_year_income_kind_no_replace_update BEFORE UPDATE ON filing_year_income_kind FOR EACH ROW WHEN EXISTS (SELECT 1 FROM filing_year_income_kind o WHERE o.rowid <> OLD.rowid AND ((o.year = NEW.year AND o.kind = NEW.kind))) BEGIN SELECT RAISE(ABORT, 'filing_year_income_kind_already_exists'); END",
    "CREATE TRIGGER filing_year_confirmation_no_replace_insert BEFORE INSERT ON filing_year_confirmation FOR EACH ROW WHEN EXISTS (SELECT 1 FROM filing_year_confirmation o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.year = NEW.year AND o.code = NEW.code AND o.invalidated_at IS NULL AND NEW.invalidated_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'filing_year_confirmation_already_exists'); END",
    "CREATE TRIGGER filing_year_confirmation_no_replace_update BEFORE UPDATE ON filing_year_confirmation FOR EACH ROW WHEN EXISTS (SELECT 1 FROM filing_year_confirmation o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.year = NEW.year AND o.code = NEW.code AND o.invalidated_at IS NULL AND NEW.invalidated_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'filing_year_confirmation_already_exists'); END",
    "CREATE TRIGGER filing_year_event_no_replace_insert BEFORE INSERT ON filing_year_event FOR EACH ROW WHEN EXISTS (SELECT 1 FROM filing_year_event o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'filing_year_event_already_exists'); END",
    "CREATE TRIGGER filing_year_event_no_replace_update BEFORE UPDATE ON filing_year_event FOR EACH ROW WHEN EXISTS (SELECT 1 FROM filing_year_event o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'filing_year_event_already_exists'); END",
    "CREATE TRIGGER closing_import_no_replace_insert BEFORE INSERT ON closing_import FOR EACH ROW WHEN EXISTS (SELECT 1 FROM closing_import o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'closing_import_already_exists'); END",
    "CREATE TRIGGER closing_import_no_replace_update BEFORE UPDATE ON closing_import FOR EACH ROW WHEN EXISTS (SELECT 1 FROM closing_import o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'closing_import_already_exists'); END",
    "CREATE TRIGGER filing_input_no_replace_insert BEFORE INSERT ON filing_input FOR EACH ROW WHEN EXISTS (SELECT 1 FROM filing_input o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.year = NEW.year AND o.type = NEW.type AND o.type IN ('TAXPAYER', 'BUSINESS', 'PREPAYMENT') AND NEW.type IN ('TAXPAYER', 'BUSINESS', 'PREPAYMENT')))) BEGIN SELECT RAISE(ABORT, 'filing_input_already_exists'); END",
    "CREATE TRIGGER filing_input_no_replace_update BEFORE UPDATE ON filing_input FOR EACH ROW WHEN EXISTS (SELECT 1 FROM filing_input o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.year = NEW.year AND o.type = NEW.type AND o.type IN ('TAXPAYER', 'BUSINESS', 'PREPAYMENT') AND NEW.type IN ('TAXPAYER', 'BUSINESS', 'PREPAYMENT')))) BEGIN SELECT RAISE(ABORT, 'filing_input_already_exists'); END",
    "CREATE TRIGGER calculation_run_no_replace_insert BEFORE INSERT ON calculation_run FOR EACH ROW WHEN EXISTS (SELECT 1 FROM calculation_run o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'calculation_run_already_exists'); END",
    "CREATE TRIGGER calculation_run_no_replace_update BEFORE UPDATE ON calculation_run FOR EACH ROW WHEN EXISTS (SELECT 1 FROM calculation_run o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'calculation_run_already_exists'); END",
    "CREATE TRIGGER loss_carryover_no_replace_insert BEFORE INSERT ON loss_carryover FOR EACH ROW WHEN EXISTS (SELECT 1 FROM loss_carryover o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.origin_year = NEW.origin_year AND o.kind = NEW.kind AND o.voided_at IS NULL AND NEW.voided_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'loss_carryover_already_exists'); END",
    "CREATE TRIGGER loss_carryover_no_replace_update BEFORE UPDATE ON loss_carryover FOR EACH ROW WHEN EXISTS (SELECT 1 FROM loss_carryover o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.origin_year = NEW.origin_year AND o.kind = NEW.kind AND o.voided_at IS NULL AND NEW.voided_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'loss_carryover_already_exists'); END",
    "CREATE TRIGGER loss_carryover_usage_no_replace_insert BEFORE INSERT ON loss_carryover_usage FOR EACH ROW WHEN EXISTS (SELECT 1 FROM loss_carryover_usage o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.loss_carryover_id = NEW.loss_carryover_id AND o.used_year = NEW.used_year AND o.voided_at IS NULL AND NEW.voided_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'loss_carryover_usage_already_exists'); END",
    "CREATE TRIGGER loss_carryover_usage_no_replace_update BEFORE UPDATE ON loss_carryover_usage FOR EACH ROW WHEN EXISTS (SELECT 1 FROM loss_carryover_usage o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.loss_carryover_id = NEW.loss_carryover_id AND o.used_year = NEW.used_year AND o.voided_at IS NULL AND NEW.voided_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'loss_carryover_usage_already_exists'); END",
    "CREATE TRIGGER document_link_no_replace_insert BEFORE INSERT ON document_link FOR EACH ROW WHEN EXISTS (SELECT 1 FROM document_link o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'document_link_already_exists'); END",
    "CREATE TRIGGER document_link_no_replace_update BEFORE UPDATE ON document_link FOR EACH ROW WHEN EXISTS (SELECT 1 FROM document_link o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'document_link_already_exists'); END",
    "CREATE TRIGGER generated_report_no_replace_insert BEFORE INSERT ON generated_report FOR EACH ROW WHEN EXISTS (SELECT 1 FROM generated_report o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.document_id = NEW.document_id))) BEGIN SELECT RAISE(ABORT, 'generated_report_already_exists'); END",
    "CREATE TRIGGER generated_report_no_replace_update BEFORE UPDATE ON generated_report FOR EACH ROW WHEN EXISTS (SELECT 1 FROM generated_report o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.document_id = NEW.document_id))) BEGIN SELECT RAISE(ABORT, 'generated_report_already_exists'); END",
)


def upgrade() -> None:
    op.create_table(
        "audit_log",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("table_name", sa.Text(), nullable=False),
        sa.Column("row_id", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("before_json", sa.Text(), nullable=True),
        sa.Column("after_json", sa.Text(), nullable=True),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "action IN ('CREATE', 'UPDATE', 'VOID')", name=op.f("ck_audit_log_action_is_known")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_log")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_audit_log_table_name_row_id"), "audit_log", ["table_name", "row_id"], unique=False
    )
    op.create_table(
        "document",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("received_as", sa.Text(), nullable=False),
        sa.Column("object_key", sa.Text(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("file_name", sa.Text(), nullable=False),
        sa.Column("media_type", sa.Text(), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("transaction_date", sa.Text(), nullable=True),
        sa.Column("amount", sa.Integer(), nullable=True),
        sa.Column("counterparty", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("voided_at", sa.Text(), nullable=True),
        sa.Column("void_reason", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('RECEIPT', 'INVOICE_ISSUED', 'INVOICE_RECEIVED', 'IMPORT_FILE', 'CERTIFICATE', 'GENERATED', 'OTHER')",
            name=op.f("ck_document_kind_is_known"),
        ),
        sa.CheckConstraint(
            "kind NOT IN ('RECEIPT', 'INVOICE_ISSUED', 'INVOICE_RECEIVED') OR (transaction_date IS NOT NULL AND amount IS NOT NULL AND counterparty IS NOT NULL)",
            name=op.f("ck_document_is_searchable"),
        ),
        sa.CheckConstraint(
            "received_as IN ('ELECTRONIC', 'PAPER_COPY')",
            name=op.f("ck_document_received_as_is_known"),
        ),
        sa.CheckConstraint(
            "(voided_at IS NULL) = (void_reason IS NULL)", name=op.f("ck_document_void_has_reason")
        ),
        sa.CheckConstraint(
            "amount IS NULL OR amount >= 0", name=op.f("ck_document_amount_is_not_negative")
        ),
        sa.CheckConstraint("byte_size > 0", name=op.f("ck_document_has_content")),
        sa.CheckConstraint("length(sha256) = 64", name=op.f("ck_document_sha256_length")),
        sa.CheckConstraint(
            "transaction_date IS NULL OR date(transaction_date) IS transaction_date",
            name=op.f("ck_document_transaction_date_is_date"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document")),
        sqlite_strict=True,
    )
    op.create_index(op.f("ix_document_counterparty"), "document", ["counterparty"], unique=False)
    op.create_index(
        op.f("ix_document_transaction_date"), "document", ["transaction_date"], unique=False
    )
    op.create_index(
        "uq_document_import_file",
        "document",
        ["sha256"],
        unique=True,
        sqlite_where=sa.text("kind = 'IMPORT_FILE'"),
    )
    op.create_table(
        "filing_year",
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("active_import_id", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "state IN ('OPEN', 'FINALIZED')", name=op.f("ck_filing_year_state_is_known")
        ),
        sa.PrimaryKeyConstraint("year", name=op.f("pk_filing_year")),
        sqlite_strict=True,
    )
    op.create_table(
        "idempotency_key",
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("status", sa.Integer(), nullable=False),
        sa.Column("response_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_idempotency_key")),
        sqlite_strict=True,
    )
    op.create_table(
        "tax_rule",
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("date_basis", sa.Text(), nullable=False),
        sa.Column("rounding", sa.Text(), nullable=True),
        sa.Column("rounding_unit", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "date_basis IN ('TAX_YEAR', 'TRANSACTION_DATE', 'PAYMENT_DATE', 'ACQUISITION_DATE')",
            name=op.f("ck_tax_rule_ck_tax_rule_date_basis"),
        ),
        sa.CheckConstraint(
            "rounding IN ('FLOOR', 'CEIL', 'HALF_UP')",
            name=op.f("ck_tax_rule_ck_tax_rule_rounding"),
        ),
        sa.CheckConstraint(
            "(rounding IS NULL) = (rounding_unit IS NULL) AND rounding_unit > 0",
            name=op.f("ck_tax_rule_ck_tax_rule_rounding_unit"),
        ),
        sa.PrimaryKeyConstraint("code", name=op.f("pk_tax_rule")),
        sqlite_strict=True,
    )
    op.create_table(
        "closing_import",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("snapshot_id", sa.Text(), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=True),
        sa.Column("snapshot_created_at", sa.Text(), nullable=True),
        sa.Column("contract_version", sa.Text(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("content_sha256", sa.Text(), nullable=False),
        sa.Column("trial_notes_json", sa.Text(), nullable=True),
        sa.Column("imported_at", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "(kind = 'FINAL') = (snapshot_id IS NOT NULL) AND (snapshot_id IS NULL) = (revision IS NULL) AND (kind = 'TRIAL') = (trial_notes_json IS NOT NULL)",
            name=op.f("ck_closing_import_kind_fits_version"),
        ),
        sa.CheckConstraint(
            "kind IN ('FINAL', 'TRIAL')", name=op.f("ck_closing_import_kind_is_known")
        ),
        sa.ForeignKeyConstraint(
            ["year"], ["filing_year.year"], name=op.f("fk_closing_import_year")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_closing_import")),
        sqlite_strict=True,
    )
    op.create_index(op.f("ix_closing_import_year"), "closing_import", ["year"], unique=False)
    op.create_table(
        "filing_input",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("content_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "type IN ('TAXPAYER', 'BUSINESS', 'OTHER_INCOME', 'DEDUCTION', 'FAMILY', 'PREPAYMENT', 'UNPAID_WITHHOLDING')",
            name=op.f("ck_filing_input_type_is_known"),
        ),
        sa.ForeignKeyConstraint(["year"], ["filing_year.year"], name=op.f("fk_filing_input_year")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_filing_input")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_filing_input_year_type"), "filing_input", ["year", "type"], unique=False
    )
    op.create_index(
        "uq_filing_input_single",
        "filing_input",
        ["year", "type"],
        unique=True,
        sqlite_where=sa.text("type IN ('TAXPAYER', 'BUSINESS', 'PREPAYMENT')"),
    )
    op.create_table(
        "filing_year_confirmation",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("confirmed_at", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("invalidated_at", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(code LIKE 'UNSUPPORTED%') = (answer IN ('NONE', 'EXISTS'))",
            name=op.f("ck_filing_year_confirmation_answer_fits_code"),
        ),
        sa.CheckConstraint(
            "answer IN ('YES', 'NO', 'NONE', 'EXISTS')",
            name=op.f("ck_filing_year_confirmation_answer_is_known"),
        ),
        sa.CheckConstraint(
            "code IN ('COPIED_SETTINGS', 'UNSUPPORTED_INCOME', 'UNSUPPORTED_TAX_CREDIT', 'UNSUPPORTED_DEDUCTION', 'UNSUPPORTED_LOSS', 'ELECTRONIC_BOOKS_KEPT', 'ELECTRONIC_BOOKS_NOTICE', 'UNPAID_WITHHOLDING')",
            name=op.f("ck_filing_year_confirmation_code_is_known"),
        ),
        sa.ForeignKeyConstraint(
            ["year"], ["filing_year.year"], name=op.f("fk_filing_year_confirmation_year")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_filing_year_confirmation")),
        sqlite_strict=True,
    )
    op.create_index(
        "uq_filing_year_confirmation_active",
        "filing_year_confirmation",
        ["year", "code"],
        unique=True,
        sqlite_where=sa.text("invalidated_at IS NULL"),
    )
    op.create_table(
        "filing_year_income_kind",
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "kind IN ('REAL_ESTATE', 'INTEREST', 'DIVIDEND', 'SALARY', 'PUBLIC_PENSION', 'MISC_BUSINESS', 'MISC_OTHER', 'TRANSFER', 'OCCASIONAL', 'GENERAL_STOCK', 'LISTED_STOCK', 'LISTED_DIVIDEND', 'FUTURES')",
            name=op.f("ck_filing_year_income_kind_kind_is_known"),
        ),
        sa.ForeignKeyConstraint(
            ["year"], ["filing_year.year"], name=op.f("fk_filing_year_income_kind_year")
        ),
        sa.PrimaryKeyConstraint("year", "kind", name=op.f("pk_filing_year_income_kind")),
        sqlite_strict=True,
    )
    op.create_table(
        "filing_year_setting",
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("electronic_books", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "electronic_books IN ('NONE', 'SUPERIOR', 'SEAMLESS')",
            name=op.f("ck_filing_year_setting_electronic_books_is_known"),
        ),
        sa.ForeignKeyConstraint(
            ["year"], ["filing_year.year"], name=op.f("fk_filing_year_setting_year")
        ),
        sa.PrimaryKeyConstraint("year", name=op.f("pk_filing_year_setting")),
        sqlite_strict=True,
    )
    op.create_table(
        "tax_rule_set",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("rule_code", sa.Text(), nullable=False),
        sa.Column("valid_from", sa.Text(), nullable=False),
        sa.Column("valid_to", sa.Text(), nullable=False),
        sa.Column("source_title", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "valid_from <= valid_to", name=op.f("ck_tax_rule_set_ck_tax_rule_set_period")
        ),
        sa.CheckConstraint(
            "valid_from IS date(valid_from)",
            name=op.f("ck_tax_rule_set_ck_tax_rule_set_valid_from"),
        ),
        sa.CheckConstraint(
            "valid_to IS date(valid_to)", name=op.f("ck_tax_rule_set_ck_tax_rule_set_valid_to")
        ),
        sa.ForeignKeyConstraint(
            ["rule_code"], ["tax_rule.code"], name=op.f("fk_tax_rule_set_rule_code")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tax_rule_set")),
        sa.UniqueConstraint("rule_code", "valid_from", name="uq_tax_rule_set_start"),
        sqlite_strict=True,
    )
    op.create_table(
        "calculation_run",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("closing_import_id", sa.Text(), nullable=False),
        sa.Column("input_hash", sa.Text(), nullable=False),
        sa.Column("input_json", sa.Text(), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["closing_import_id"],
            ["closing_import.id"],
            name=op.f("fk_calculation_run_closing_import_id"),
        ),
        sa.ForeignKeyConstraint(
            ["year"], ["filing_year.year"], name=op.f("fk_calculation_run_year")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_calculation_run")),
        sqlite_strict=True,
    )
    op.create_index(op.f("ix_calculation_run_year"), "calculation_run", ["year"], unique=False)
    op.create_table(
        "tax_rule_row",
        sa.Column("set_id", sa.Text(), nullable=False),
        sa.Column("key1", sa.Text(), nullable=False),
        sa.Column("key2", sa.Text(), nullable=False),
        sa.Column("lower_amount", sa.Integer(), nullable=False),
        sa.Column("upper_amount", sa.Integer(), nullable=True),
        sa.Column("amount", sa.Integer(), nullable=True),
        sa.Column("pre_divisor", sa.Integer(), nullable=True),
        sa.Column("pre_unit", sa.Integer(), nullable=True),
        sa.Column("rate_num", sa.Integer(), nullable=True),
        sa.Column("rate_den", sa.Integer(), nullable=True),
        sa.Column("offset_amount", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "(rate_num IS NULL) = (rate_den IS NULL) AND rate_num >= 0 AND rate_den > 0",
            name=op.f("ck_tax_rule_row_ck_tax_rule_row_rate"),
        ),
        sa.CheckConstraint(
            "upper_amount > lower_amount", name=op.f("ck_tax_rule_row_ck_tax_rule_row_band")
        ),
        sa.ForeignKeyConstraint(
            ["set_id"], ["tax_rule_set.id"], name=op.f("fk_tax_rule_row_set_id"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint(
            "set_id", "key1", "key2", "lower_amount", name=op.f("pk_tax_rule_row")
        ),
        sqlite_strict=True,
    )
    op.create_table(
        "filing_year_event",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("closing_import_id", sa.Text(), nullable=False),
        sa.Column("calculation_run_id", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "kind = 'FINALIZE' OR reason IS NOT NULL",
            name=op.f("ck_filing_year_event_unfinalize_has_reason"),
        ),
        sa.CheckConstraint(
            "kind IN ('FINALIZE', 'UNFINALIZE')", name=op.f("ck_filing_year_event_kind_is_known")
        ),
        sa.ForeignKeyConstraint(
            ["calculation_run_id"],
            ["calculation_run.id"],
            name=op.f("fk_filing_year_event_calculation_run_id"),
        ),
        sa.ForeignKeyConstraint(
            ["closing_import_id"],
            ["closing_import.id"],
            name=op.f("fk_filing_year_event_closing_import_id"),
        ),
        sa.ForeignKeyConstraint(
            ["year"], ["filing_year.year"], name=op.f("fk_filing_year_event_year")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_filing_year_event")),
        sqlite_strict=True,
    )
    op.create_index(op.f("ix_filing_year_event_year"), "filing_year_event", ["year"], unique=False)
    op.create_table(
        "generated_report",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("document_id", sa.Text(), nullable=False),
        sa.Column("report", sa.Text(), nullable=False),
        sa.Column("format", sa.Text(), nullable=False),
        sa.Column("closing_import_id", sa.Text(), nullable=False),
        sa.Column("calculation_run_id", sa.Text(), nullable=True),
        sa.Column("procedure_version", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "format IN ('PDF', 'XTX')", name=op.f("ck_generated_report_format_is_known")
        ),
        sa.ForeignKeyConstraint(
            ["calculation_run_id"],
            ["calculation_run.id"],
            name=op.f("fk_generated_report_calculation_run_id"),
        ),
        sa.ForeignKeyConstraint(
            ["closing_import_id"],
            ["closing_import.id"],
            name=op.f("fk_generated_report_closing_import_id"),
        ),
        sa.ForeignKeyConstraint(
            ["document_id"], ["document.id"], name=op.f("fk_generated_report_document_id")
        ),
        sa.ForeignKeyConstraint(
            ["year"], ["filing_year.year"], name=op.f("fk_generated_report_year")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_generated_report")),
        sa.UniqueConstraint("document_id", name=op.f("uq_generated_report_document_id")),
        sqlite_strict=True,
    )
    op.create_index(op.f("ix_generated_report_year"), "generated_report", ["year"], unique=False)
    op.create_table(
        "loss_carryover",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("origin_year", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("origin_return_type", sa.Text(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("calculation_run_id", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("voided_at", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(source = 'CALCULATED') = (calculation_run_id IS NOT NULL)",
            name=op.f("ck_loss_carryover_source_has_run"),
        ),
        sa.CheckConstraint(
            "kind IN ('NET_LOSS', 'VARIABLE_INCOME', 'DISASTER_ASSET', 'CASUALTY_LOSS', 'LISTED_STOCK', 'FUTURES')",
            name=op.f("ck_loss_carryover_kind_is_known"),
        ),
        sa.CheckConstraint(
            "origin_return_type IN ('BLUE', 'WHITE')",
            name=op.f("ck_loss_carryover_origin_return_type_is_known"),
        ),
        sa.CheckConstraint(
            "source IN ('CALCULATED', 'ENTERED')", name=op.f("ck_loss_carryover_source_is_known")
        ),
        sa.CheckConstraint("amount > 0", name=op.f("ck_loss_carryover_amount_is_positive")),
        sa.ForeignKeyConstraint(
            ["calculation_run_id"],
            ["calculation_run.id"],
            name=op.f("fk_loss_carryover_calculation_run_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_loss_carryover")),
        sqlite_strict=True,
    )
    op.create_index(
        "uq_loss_carryover_active",
        "loss_carryover",
        ["origin_year", "kind"],
        unique=True,
        sqlite_where=sa.text("voided_at IS NULL"),
    )
    op.create_table(
        "document_link",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("document_id", sa.Text(), nullable=False),
        sa.Column("filing_input_id", sa.Text(), nullable=True),
        sa.Column("loss_carryover_id", sa.Text(), nullable=True),
        sa.Column("linked_at", sa.Text(), nullable=False),
        sa.Column("linked_by", sa.Text(), nullable=False),
        sa.Column("unlinked_at", sa.Text(), nullable=True),
        sa.Column("unlinked_by", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(filing_input_id IS NOT NULL) + (loss_carryover_id IS NOT NULL) = 1",
            name=op.f("ck_document_link_has_one_target"),
        ),
        sa.CheckConstraint(
            "(unlinked_at IS NULL) = (unlinked_by IS NULL)",
            name=op.f("ck_document_link_unlink_has_actor"),
        ),
        sa.ForeignKeyConstraint(
            ["document_id"], ["document.id"], name=op.f("fk_document_link_document_id")
        ),
        sa.ForeignKeyConstraint(
            ["loss_carryover_id"],
            ["loss_carryover.id"],
            name=op.f("fk_document_link_loss_carryover_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_link")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_document_link_document_id"), "document_link", ["document_id"], unique=False
    )
    op.create_index(
        op.f("ix_document_link_filing_input_id"), "document_link", ["filing_input_id"], unique=False
    )
    op.create_index(
        op.f("ix_document_link_loss_carryover_id"),
        "document_link",
        ["loss_carryover_id"],
        unique=False,
    )
    op.create_table(
        "loss_carryover_usage",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("loss_carryover_id", sa.Text(), nullable=False),
        sa.Column("used_year", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("calculation_run_id", sa.Text(), nullable=False),
        sa.Column("voided_at", sa.Text(), nullable=True),
        sa.CheckConstraint("amount > 0", name=op.f("ck_loss_carryover_usage_amount_is_positive")),
        sa.ForeignKeyConstraint(
            ["calculation_run_id"],
            ["calculation_run.id"],
            name=op.f("fk_loss_carryover_usage_calculation_run_id"),
        ),
        sa.ForeignKeyConstraint(
            ["loss_carryover_id"],
            ["loss_carryover.id"],
            name=op.f("fk_loss_carryover_usage_loss_carryover_id"),
        ),
        sa.ForeignKeyConstraint(
            ["used_year"], ["filing_year.year"], name=op.f("fk_loss_carryover_usage_used_year")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_loss_carryover_usage")),
        sqlite_strict=True,
    )
    op.create_index(
        "uq_loss_carryover_usage_active",
        "loss_carryover_usage",
        ["loss_carryover_id", "used_year"],
        unique=True,
        sqlite_where=sa.text("voided_at IS NULL"),
    )
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    raise NotImplementedError("戻すときは、バックアップから復元する")
