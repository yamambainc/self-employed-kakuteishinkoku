"""決算サービスの最初のスキーマ"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

# トリガーとビュー。後の版で定義が変わっても、この版の内容を保つために、文字列のまま置く
STATEMENTS = (
    "CREATE VIEW posted_line AS SELECT l.*, e.year, e.entry_no, e.entry_date, e.kind, CASE l.side WHEN 'DEBIT' THEN l.amount ELSE -l.amount END AS signed_amount FROM journal_line l JOIN journal_entry e ON e.id = l.entry_id WHERE e.state = 'POSTED'",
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
    "CREATE TRIGGER partner_invoice_registration_overlap_insert BEFORE INSERT ON partner_invoice_registration FOR EACH ROW WHEN EXISTS (SELECT 1 FROM partner_invoice_registration o WHERE o.partner_id = NEW.partner_id AND o.id <> NEW.id AND o.valid_from <= NEW.valid_to AND NEW.valid_from <= o.valid_to) BEGIN SELECT RAISE(ABORT, 'partner_invoice_registration_overlap'); END",
    "CREATE TRIGGER partner_invoice_registration_overlap_update BEFORE UPDATE ON partner_invoice_registration FOR EACH ROW WHEN EXISTS (SELECT 1 FROM partner_invoice_registration o WHERE o.partner_id = NEW.partner_id AND o.id <> NEW.id AND o.valid_from <= NEW.valid_to AND NEW.valid_from <= o.valid_to) BEGIN SELECT RAISE(ABORT, 'partner_invoice_registration_overlap'); END",
    "CREATE TRIGGER journal_entry_starts_building BEFORE INSERT ON journal_entry FOR EACH ROW WHEN NEW.state <> 'BUILDING' BEGIN SELECT RAISE(ABORT, 'entry_must_start_building'); END",
    "CREATE TRIGGER journal_entry_balance BEFORE UPDATE ON journal_entry FOR EACH ROW WHEN NEW.state = 'POSTED' AND OLD.state = 'BUILDING' AND ((SELECT coalesce(sum(CASE side WHEN 'DEBIT' THEN amount ELSE -amount END), 0) FROM journal_line WHERE entry_id = NEW.id) <> 0 OR (SELECT count(*) FROM journal_line WHERE entry_id = NEW.id) < 2) BEGIN SELECT RAISE(ABORT, 'entry_is_unbalanced'); END",
    "CREATE TRIGGER journal_entry_date BEFORE UPDATE ON journal_entry FOR EACH ROW WHEN NEW.state = 'POSTED' AND OLD.state = 'BUILDING' AND NOT EXISTS (SELECT 1 FROM fiscal_year y WHERE y.year = NEW.year AND substr(NEW.entry_date, 1, 4) = CAST(y.year AS TEXT) AND NEW.entry_date >= y.book_start_date) BEGIN SELECT RAISE(ABORT, 'entry_date_is_out_of_year'); END",
    "CREATE TRIGGER journal_entry_year_open BEFORE UPDATE ON journal_entry FOR EACH ROW WHEN NEW.state = 'POSTED' AND OLD.state = 'BUILDING' AND NOT EXISTS (SELECT 1 FROM fiscal_year y WHERE y.year = NEW.year AND y.state = 'OPEN') BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END",
    "CREATE TRIGGER journal_entry_posted_no_update BEFORE UPDATE ON journal_entry FOR EACH ROW WHEN OLD.state = 'POSTED' BEGIN SELECT RAISE(ABORT, 'posted_entry_is_fixed'); END",
    "CREATE TRIGGER journal_entry_posted_no_delete BEFORE DELETE ON journal_entry FOR EACH ROW WHEN OLD.state = 'POSTED' BEGIN SELECT RAISE(ABORT, 'posted_entry_is_fixed'); END",
    "CREATE TRIGGER journal_line_posted_no_insert BEFORE INSERT ON journal_line FOR EACH ROW WHEN (SELECT state FROM journal_entry WHERE id = NEW.entry_id) = 'POSTED' BEGIN SELECT RAISE(ABORT, 'posted_entry_is_fixed'); END",
    "CREATE TRIGGER journal_line_posted_no_update BEFORE UPDATE ON journal_line FOR EACH ROW WHEN (SELECT state FROM journal_entry WHERE id = NEW.entry_id) = 'POSTED' OR (SELECT state FROM journal_entry WHERE id = OLD.entry_id) = 'POSTED' BEGIN SELECT RAISE(ABORT, 'posted_entry_is_fixed'); END",
    "CREATE TRIGGER journal_line_posted_no_delete BEFORE DELETE ON journal_line FOR EACH ROW WHEN (SELECT state FROM journal_entry WHERE id = OLD.entry_id) = 'POSTED' BEGIN SELECT RAISE(ABORT, 'posted_entry_is_fixed'); END",
    "CREATE TRIGGER fiscal_year_setting_closed BEFORE UPDATE ON fiscal_year_setting FOR EACH ROW WHEN (SELECT state FROM fiscal_year WHERE year = OLD.year) = 'CLOSED' BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END",
    "CREATE TRIGGER source_line_fixed_columns BEFORE UPDATE ON source_line FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.source_id IS NOT OLD.source_id OR NEW.line_date IS NOT OLD.line_date OR NEW.direction IS NOT OLD.direction OR NEW.amount IS NOT OLD.amount OR NEW.balance_amount IS NOT OLD.balance_amount OR NEW.identity_key IS NOT OLD.identity_key OR NEW.occurrence_no IS NOT OLD.occurrence_no OR NEW.kind_code IS NOT OLD.kind_code BEGIN SELECT RAISE(ABORT, 'source_line_is_fixed'); END",
    "CREATE TRIGGER source_line_no_delete BEFORE DELETE ON source_line FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'source_line_is_not_deletable'); END",
    "CREATE TRIGGER account_fixed_columns BEFORE UPDATE ON account FOR EACH ROW WHEN NEW.code IS NOT OLD.code OR NEW.category IS NOT OLD.category OR NEW.system_role IS NOT OLD.system_role BEGIN SELECT RAISE(ABORT, 'account_is_fixed'); END",
    "CREATE TRIGGER account_no_delete BEFORE DELETE ON account FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'account_is_not_deletable'); END",
    "CREATE TRIGGER tax_category_fixed_columns BEFORE UPDATE ON tax_category FOR EACH ROW WHEN NEW.code IS NOT OLD.code OR NEW.side IS NOT OLD.side OR NEW.treatment IS NOT OLD.treatment OR NEW.rate_kind IS NOT OLD.rate_kind BEGIN SELECT RAISE(ABORT, 'tax_category_is_fixed'); END",
    "CREATE TRIGGER tax_category_no_delete BEFORE DELETE ON tax_category FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'tax_category_is_not_deletable'); END",
    "CREATE TRIGGER import_source_fixed_columns BEFORE UPDATE ON import_source FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.nature IS NOT OLD.nature OR NEW.ledger_account_code IS NOT OLD.ledger_account_code OR NEW.parent_source_id IS NOT OLD.parent_source_id OR NEW.external_account_hash IS NOT OLD.external_account_hash BEGIN SELECT RAISE(ABORT, 'import_source_is_fixed'); END",
    "CREATE TRIGGER import_source_start_in_use BEFORE UPDATE ON import_source FOR EACH ROW WHEN NEW.booking_started_on > OLD.booking_started_on AND EXISTS (SELECT 1 FROM import_file f WHERE f.source_id = OLD.id) BEGIN SELECT RAISE(ABORT, 'import_source_is_in_use'); END",
    "CREATE TRIGGER import_source_no_delete BEFORE DELETE ON import_source FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'import_source_is_not_deletable'); END",
    "CREATE TRIGGER import_file_no_update BEFORE UPDATE ON import_file FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'import_file_is_append_only'); END",
    "CREATE TRIGGER import_file_no_delete BEFORE DELETE ON import_file FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'import_file_is_append_only'); END",
    "CREATE TRIGGER source_line_origin_no_update BEFORE UPDATE ON source_line_origin FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'source_line_origin_is_append_only'); END",
    "CREATE TRIGGER source_line_origin_no_delete BEFORE DELETE ON source_line_origin FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'source_line_origin_is_append_only'); END",
    "CREATE TRIGGER fiscal_year_event_no_update BEFORE UPDATE ON fiscal_year_event FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'fiscal_year_event_is_append_only'); END",
    "CREATE TRIGGER fiscal_year_event_no_delete BEFORE DELETE ON fiscal_year_event FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'fiscal_year_event_is_append_only'); END",
    "CREATE TRIGGER fiscal_year_fixed_columns BEFORE UPDATE ON fiscal_year FOR EACH ROW WHEN NEW.year IS NOT OLD.year BEGIN SELECT RAISE(ABORT, 'fiscal_year_is_fixed'); END",
    "CREATE TRIGGER fiscal_year_no_delete BEFORE DELETE ON fiscal_year FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'fiscal_year_is_not_deletable'); END",
    "CREATE TRIGGER fiscal_year_start_covers_entries BEFORE UPDATE ON fiscal_year FOR EACH ROW WHEN EXISTS (SELECT 1 FROM journal_entry e WHERE e.year = OLD.year AND e.entry_date < NEW.book_start_date) BEGIN SELECT RAISE(ABORT, 'entry_is_before_book_start'); END",
    "CREATE TRIGGER fiscal_year_setting_fixed_columns BEFORE UPDATE ON fiscal_year_setting FOR EACH ROW WHEN NEW.year IS NOT OLD.year BEGIN SELECT RAISE(ABORT, 'fiscal_year_setting_is_fixed'); END",
    "CREATE TRIGGER fiscal_year_setting_no_delete BEFORE DELETE ON fiscal_year_setting FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'fiscal_year_setting_is_not_deletable'); END",
    "CREATE TRIGGER transaction_posting_no_delete BEFORE DELETE ON transaction_posting FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'transaction_posting_is_not_deletable'); END",
    "CREATE TRIGGER transaction_posting_fixed_columns BEFORE UPDATE ON transaction_posting FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.transaction_id IS NOT OLD.transaction_id OR NEW.journal_entry_id IS NOT OLD.journal_entry_id OR NEW.is_entry_created IS NOT OLD.is_entry_created BEGIN SELECT RAISE(ABORT, 'transaction_posting_is_fixed'); END",
    "CREATE TRIGGER transaction_posting_closed BEFORE UPDATE ON transaction_posting FOR EACH ROW WHEN OLD.released_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'transaction_posting_is_closed'); END",
    "CREATE TRIGGER transaction_link_no_delete BEFORE DELETE ON transaction_link FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'transaction_link_is_not_deletable'); END",
    "CREATE TRIGGER transaction_link_fixed_columns BEFORE UPDATE ON transaction_link FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.transaction_id IS NOT OLD.transaction_id OR NEW.source_line_id IS NOT OLD.source_line_id OR NEW.linked_at IS NOT OLD.linked_at OR NEW.linked_by IS NOT OLD.linked_by BEGIN SELECT RAISE(ABORT, 'transaction_link_is_fixed'); END",
    "CREATE TRIGGER transaction_link_closed BEFORE UPDATE ON transaction_link FOR EACH ROW WHEN OLD.unlinked_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'transaction_link_is_closed'); END",
    "CREATE TRIGGER document_link_no_delete BEFORE DELETE ON document_link FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'document_link_is_not_deletable'); END",
    "CREATE TRIGGER document_link_fixed_columns BEFORE UPDATE ON document_link FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.document_id IS NOT OLD.document_id OR NEW.journal_entry_id IS NOT OLD.journal_entry_id OR NEW.linked_at IS NOT OLD.linked_at OR NEW.linked_by IS NOT OLD.linked_by BEGIN SELECT RAISE(ABORT, 'document_link_is_fixed'); END",
    "CREATE TRIGGER document_link_closed BEFORE UPDATE ON document_link FOR EACH ROW WHEN OLD.unlinked_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'document_link_is_closed'); END",
    "CREATE TRIGGER transaction_no_delete BEFORE DELETE ON \"transaction\" FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'transaction_is_not_deletable'); END",
    "CREATE TRIGGER transaction_link_one_line_per_ledger BEFORE INSERT ON transaction_link FOR EACH ROW WHEN EXISTS (SELECT 1 FROM transaction_link l JOIN source_line a ON a.id = l.source_line_id JOIN source_line b ON b.id = NEW.source_line_id JOIN import_source s ON s.id = a.source_id WHERE l.transaction_id = NEW.transaction_id AND l.unlinked_at IS NULL AND s.nature = 'LEDGER' AND a.source_id = b.source_id) BEGIN SELECT RAISE(ABORT, 'transaction_has_line_of_source'); END",
    "CREATE TRIGGER account_no_replace_insert BEFORE INSERT ON account FOR EACH ROW WHEN EXISTS (SELECT 1 FROM account o WHERE o.rowid = NEW.rowid OR ((o.code = NEW.code) OR (o.name = NEW.name) OR (o.system_role = NEW.system_role))) BEGIN SELECT RAISE(ABORT, 'account_already_exists'); END",
    "CREATE TRIGGER account_no_replace_update BEFORE UPDATE ON account FOR EACH ROW WHEN EXISTS (SELECT 1 FROM account o WHERE o.rowid <> OLD.rowid AND ((o.code = NEW.code) OR (o.name = NEW.name) OR (o.system_role = NEW.system_role))) BEGIN SELECT RAISE(ABORT, 'account_already_exists'); END",
    "CREATE TRIGGER tax_category_no_replace_insert BEFORE INSERT ON tax_category FOR EACH ROW WHEN EXISTS (SELECT 1 FROM tax_category o WHERE o.rowid = NEW.rowid OR ((o.code = NEW.code))) BEGIN SELECT RAISE(ABORT, 'tax_category_already_exists'); END",
    "CREATE TRIGGER tax_category_no_replace_update BEFORE UPDATE ON tax_category FOR EACH ROW WHEN EXISTS (SELECT 1 FROM tax_category o WHERE o.rowid <> OLD.rowid AND ((o.code = NEW.code))) BEGIN SELECT RAISE(ABORT, 'tax_category_already_exists'); END",
    "CREATE TRIGGER fiscal_year_no_replace_insert BEFORE INSERT ON fiscal_year FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fiscal_year o WHERE o.rowid = NEW.rowid OR ((o.year = NEW.year))) BEGIN SELECT RAISE(ABORT, 'fiscal_year_already_exists'); END",
    "CREATE TRIGGER fiscal_year_no_replace_update BEFORE UPDATE ON fiscal_year FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fiscal_year o WHERE o.rowid <> OLD.rowid AND ((o.year = NEW.year))) BEGIN SELECT RAISE(ABORT, 'fiscal_year_already_exists'); END",
    "CREATE TRIGGER fiscal_year_event_no_replace_insert BEFORE INSERT ON fiscal_year_event FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fiscal_year_event o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'fiscal_year_event_already_exists'); END",
    "CREATE TRIGGER fiscal_year_event_no_replace_update BEFORE UPDATE ON fiscal_year_event FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fiscal_year_event o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'fiscal_year_event_already_exists'); END",
    "CREATE TRIGGER fiscal_year_setting_no_replace_insert BEFORE INSERT ON fiscal_year_setting FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fiscal_year_setting o WHERE o.rowid = NEW.rowid OR ((o.year = NEW.year))) BEGIN SELECT RAISE(ABORT, 'fiscal_year_setting_already_exists'); END",
    "CREATE TRIGGER fiscal_year_setting_no_replace_update BEFORE UPDATE ON fiscal_year_setting FOR EACH ROW WHEN EXISTS (SELECT 1 FROM fiscal_year_setting o WHERE o.rowid <> OLD.rowid AND ((o.year = NEW.year))) BEGIN SELECT RAISE(ABORT, 'fiscal_year_setting_already_exists'); END",
    "CREATE TRIGGER import_source_no_replace_insert BEFORE INSERT ON import_source FOR EACH ROW WHEN EXISTS (SELECT 1 FROM import_source o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.external_account_hash = NEW.external_account_hash) OR (o.ledger_account_code = NEW.ledger_account_code) OR (o.name = NEW.name))) BEGIN SELECT RAISE(ABORT, 'import_source_already_exists'); END",
    "CREATE TRIGGER import_source_no_replace_update BEFORE UPDATE ON import_source FOR EACH ROW WHEN EXISTS (SELECT 1 FROM import_source o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.external_account_hash = NEW.external_account_hash) OR (o.ledger_account_code = NEW.ledger_account_code) OR (o.name = NEW.name))) BEGIN SELECT RAISE(ABORT, 'import_source_already_exists'); END",
    "CREATE TRIGGER import_file_no_replace_insert BEFORE INSERT ON import_file FOR EACH ROW WHEN EXISTS (SELECT 1 FROM import_file o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.document_id = NEW.document_id))) BEGIN SELECT RAISE(ABORT, 'import_file_already_exists'); END",
    "CREATE TRIGGER import_file_no_replace_update BEFORE UPDATE ON import_file FOR EACH ROW WHEN EXISTS (SELECT 1 FROM import_file o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.document_id = NEW.document_id))) BEGIN SELECT RAISE(ABORT, 'import_file_already_exists'); END",
    "CREATE TRIGGER source_line_no_replace_insert BEFORE INSERT ON source_line FOR EACH ROW WHEN EXISTS (SELECT 1 FROM source_line o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.source_id = NEW.source_id AND o.identity_key = NEW.identity_key AND o.occurrence_no = NEW.occurrence_no))) BEGIN SELECT RAISE(ABORT, 'source_line_already_exists'); END",
    "CREATE TRIGGER source_line_no_replace_update BEFORE UPDATE ON source_line FOR EACH ROW WHEN EXISTS (SELECT 1 FROM source_line o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.source_id = NEW.source_id AND o.identity_key = NEW.identity_key AND o.occurrence_no = NEW.occurrence_no))) BEGIN SELECT RAISE(ABORT, 'source_line_already_exists'); END",
    "CREATE TRIGGER source_line_origin_no_replace_insert BEFORE INSERT ON source_line_origin FOR EACH ROW WHEN EXISTS (SELECT 1 FROM source_line_origin o WHERE o.rowid = NEW.rowid OR ((o.import_file_id = NEW.import_file_id AND o.row_no = NEW.row_no))) BEGIN SELECT RAISE(ABORT, 'source_line_origin_already_exists'); END",
    "CREATE TRIGGER source_line_origin_no_replace_update BEFORE UPDATE ON source_line_origin FOR EACH ROW WHEN EXISTS (SELECT 1 FROM source_line_origin o WHERE o.rowid <> OLD.rowid AND ((o.import_file_id = NEW.import_file_id AND o.row_no = NEW.row_no))) BEGIN SELECT RAISE(ABORT, 'source_line_origin_already_exists'); END",
    'CREATE TRIGGER transaction_no_replace_insert BEFORE INSERT ON "transaction" FOR EACH ROW WHEN EXISTS (SELECT 1 FROM "transaction" o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, \'transaction_already_exists\'); END',
    'CREATE TRIGGER transaction_no_replace_update BEFORE UPDATE ON "transaction" FOR EACH ROW WHEN EXISTS (SELECT 1 FROM "transaction" o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, \'transaction_already_exists\'); END',
    "CREATE TRIGGER transaction_link_no_replace_insert BEFORE INSERT ON transaction_link FOR EACH ROW WHEN EXISTS (SELECT 1 FROM transaction_link o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.source_line_id = NEW.source_line_id AND o.unlinked_at IS NULL AND NEW.unlinked_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'transaction_link_already_exists'); END",
    "CREATE TRIGGER transaction_link_no_replace_update BEFORE UPDATE ON transaction_link FOR EACH ROW WHEN EXISTS (SELECT 1 FROM transaction_link o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.source_line_id = NEW.source_line_id AND o.unlinked_at IS NULL AND NEW.unlinked_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'transaction_link_already_exists'); END",
    "CREATE TRIGGER transaction_posting_no_replace_insert BEFORE INSERT ON transaction_posting FOR EACH ROW WHEN EXISTS (SELECT 1 FROM transaction_posting o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.journal_entry_id = NEW.journal_entry_id AND o.released_at IS NULL AND NEW.released_at IS NULL) OR (o.transaction_id = NEW.transaction_id AND o.released_at IS NULL AND NEW.released_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'transaction_posting_already_exists'); END",
    "CREATE TRIGGER transaction_posting_no_replace_update BEFORE UPDATE ON transaction_posting FOR EACH ROW WHEN EXISTS (SELECT 1 FROM transaction_posting o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.journal_entry_id = NEW.journal_entry_id AND o.released_at IS NULL AND NEW.released_at IS NULL) OR (o.transaction_id = NEW.transaction_id AND o.released_at IS NULL AND NEW.released_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'transaction_posting_already_exists'); END",
    "CREATE TRIGGER journal_entry_no_replace_insert BEFORE INSERT ON journal_entry FOR EACH ROW WHEN EXISTS (SELECT 1 FROM journal_entry o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.corrects_entry_id = NEW.corrects_entry_id) OR (o.reverses_entry_id = NEW.reverses_entry_id) OR (o.year = NEW.year AND o.entry_no = NEW.entry_no))) BEGIN SELECT RAISE(ABORT, 'journal_entry_already_exists'); END",
    "CREATE TRIGGER journal_entry_no_replace_update BEFORE UPDATE ON journal_entry FOR EACH ROW WHEN EXISTS (SELECT 1 FROM journal_entry o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.corrects_entry_id = NEW.corrects_entry_id) OR (o.reverses_entry_id = NEW.reverses_entry_id) OR (o.year = NEW.year AND o.entry_no = NEW.entry_no))) BEGIN SELECT RAISE(ABORT, 'journal_entry_already_exists'); END",
    "CREATE TRIGGER journal_line_no_replace_insert BEFORE INSERT ON journal_line FOR EACH ROW WHEN EXISTS (SELECT 1 FROM journal_line o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.entry_id = NEW.entry_id AND o.line_no = NEW.line_no))) BEGIN SELECT RAISE(ABORT, 'journal_line_already_exists'); END",
    "CREATE TRIGGER journal_line_no_replace_update BEFORE UPDATE ON journal_line FOR EACH ROW WHEN EXISTS (SELECT 1 FROM journal_line o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.entry_id = NEW.entry_id AND o.line_no = NEW.line_no))) BEGIN SELECT RAISE(ABORT, 'journal_line_already_exists'); END",
    "CREATE TRIGGER document_link_no_replace_insert BEFORE INSERT ON document_link FOR EACH ROW WHEN EXISTS (SELECT 1 FROM document_link o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.document_id = NEW.document_id AND o.journal_entry_id = NEW.journal_entry_id AND o.unlinked_at IS NULL AND NEW.unlinked_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'document_link_already_exists'); END",
    "CREATE TRIGGER document_link_no_replace_update BEFORE UPDATE ON document_link FOR EACH ROW WHEN EXISTS (SELECT 1 FROM document_link o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.document_id = NEW.document_id AND o.journal_entry_id = NEW.journal_entry_id AND o.unlinked_at IS NULL AND NEW.unlinked_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'document_link_already_exists'); END",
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
        "fiscal_year",
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("book_start_date", sa.Text(), nullable=False),
        sa.Column("is_opening_year", sa.Integer(), nullable=False),
        sa.Column("closed_business_on", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "state IN ('OPEN', 'CLOSED')", name=op.f("ck_fiscal_year_state_is_known")
        ),
        sa.CheckConstraint(
            "book_start_date IS NULL OR date(book_start_date) IS book_start_date",
            name=op.f("ck_fiscal_year_book_start_date_is_date"),
        ),
        sa.CheckConstraint(
            "closed_business_on IS NULL OR date(closed_business_on) IS closed_business_on",
            name=op.f("ck_fiscal_year_closed_business_on_is_date"),
        ),
        sa.CheckConstraint(
            "is_opening_year IN (0, 1)", name=op.f("ck_fiscal_year_is_opening_year_is_flag")
        ),
        sa.CheckConstraint(
            "substr(book_start_date, 1, 4) = CAST(year AS TEXT)",
            name=op.f("ck_fiscal_year_starts_in_year"),
        ),
        sa.PrimaryKeyConstraint("year", name=op.f("pk_fiscal_year")),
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
        "tax_category",
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("side", sa.Text(), nullable=False),
        sa.Column("treatment", sa.Text(), nullable=False),
        sa.Column("rate_kind", sa.Text(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "(treatment = 'TAXABLE') = (rate_kind IS NOT NULL)",
            name=op.f("ck_tax_category_taxable_has_rate"),
        ),
        sa.CheckConstraint(
            "rate_kind IN ('STANDARD', 'REDUCED_FOOD', 'REDUCED_NEWSPAPER')",
            name=op.f("ck_tax_category_rate_kind_is_known"),
        ),
        sa.CheckConstraint(
            "side IN ('SALE', 'SALE_RETURN', 'PURCHASE', 'PURCHASE_RETURN', 'BAD_DEBT', 'BAD_DEBT_RECOVERY')",
            name=op.f("ck_tax_category_side_is_known"),
        ),
        sa.CheckConstraint(
            "treatment IN ('TAXABLE', 'EXPORT', 'EXEMPT', 'OUT_OF_SCOPE')",
            name=op.f("ck_tax_category_treatment_is_known"),
        ),
        sa.PrimaryKeyConstraint("code", name=op.f("pk_tax_category")),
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
        "transaction",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("merged_into_id", sa.Text(), nullable=True),
        sa.Column("related_transaction_id", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "merged_into_id IS NOT id", name=op.f("ck_transaction_merged_into_other")
        ),
        sa.ForeignKeyConstraint(
            ["merged_into_id"], ["transaction.id"], name=op.f("fk_transaction_merged_into_id")
        ),
        sa.ForeignKeyConstraint(
            ["related_transaction_id"],
            ["transaction.id"],
            name=op.f("fk_transaction_related_transaction_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transaction")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_transaction_merged_into_id"), "transaction", ["merged_into_id"], unique=False
    )
    op.create_table(
        "account",
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("report_line", sa.Text(), nullable=False),
        sa.Column("default_tax_category", sa.Text(), nullable=True),
        sa.Column("system_role", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Integer(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "category IN ('ASSET', 'LIABILITY', 'EQUITY', 'REVENUE', 'EXPENSE')",
            name=op.f("ck_account_category_is_known"),
        ),
        sa.CheckConstraint("is_active IN (0, 1)", name=op.f("ck_account_is_active_is_flag")),
        sa.ForeignKeyConstraint(
            ["default_tax_category"],
            ["tax_category.code"],
            name=op.f("fk_account_default_tax_category"),
        ),
        sa.PrimaryKeyConstraint("code", name=op.f("pk_account")),
        sa.UniqueConstraint("name", name=op.f("uq_account_name")),
        sa.UniqueConstraint("system_role", name=op.f("uq_account_system_role")),
        sqlite_strict=True,
    )
    op.create_table(
        "fiscal_year_event",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "kind = 'CLOSE' OR reason IS NOT NULL",
            name=op.f("ck_fiscal_year_event_reopen_has_reason"),
        ),
        sa.CheckConstraint(
            "kind IN ('CLOSE', 'REOPEN')", name=op.f("ck_fiscal_year_event_kind_is_known")
        ),
        sa.ForeignKeyConstraint(
            ["year"], ["fiscal_year.year"], name=op.f("fk_fiscal_year_event_year")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fiscal_year_event")),
        sqlite_strict=True,
    )
    op.create_table(
        "fiscal_year_setting",
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("return_type", sa.Text(), nullable=False),
        sa.Column("consumption_tax_method", sa.Text(), nullable=False),
        sa.Column("consumption_tax_special_code", sa.Text(), nullable=True),
        sa.Column("taxable_from", sa.Text(), nullable=True),
        sa.Column("base_period_sales_amount", sa.Integer(), nullable=True),
        sa.Column("specified_period_sales_amount", sa.Integer(), nullable=True),
        sa.Column("interim_national_amount", sa.Integer(), nullable=True),
        sa.Column("interim_local_amount", sa.Integer(), nullable=True),
        sa.Column("simplified_category", sa.Text(), nullable=True),
        sa.Column("tax_accounting", sa.Text(), nullable=False),
        sa.Column("invoice_registration_no", sa.Text(), nullable=True),
        sa.Column("invoice_registered_on", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "consumption_tax_method <> 'EXEMPT' OR tax_accounting = 'INCLUDED'",
            name=op.f("ck_fiscal_year_setting_exempt_is_tax_included"),
        ),
        sa.CheckConstraint(
            "consumption_tax_method = 'EXEMPT' OR taxable_from IS NOT NULL",
            name=op.f("ck_fiscal_year_setting_taxable_has_start"),
        ),
        sa.CheckConstraint(
            "consumption_tax_method IN ('EXEMPT', 'SIMPLIFIED', 'STANDARD')",
            name=op.f("ck_fiscal_year_setting_consumption_tax_method_is_known"),
        ),
        sa.CheckConstraint(
            "return_type IN ('BLUE', 'WHITE')",
            name=op.f("ck_fiscal_year_setting_return_type_is_known"),
        ),
        sa.CheckConstraint(
            "tax_accounting IN ('INCLUDED', 'EXCLUDED')",
            name=op.f("ck_fiscal_year_setting_tax_accounting_is_known"),
        ),
        sa.CheckConstraint(
            "invoice_registered_on IS NULL OR date(invoice_registered_on) IS invoice_registered_on",
            name=op.f("ck_fiscal_year_setting_invoice_registered_on_is_date"),
        ),
        sa.CheckConstraint(
            "taxable_from IS NULL OR date(taxable_from) IS taxable_from",
            name=op.f("ck_fiscal_year_setting_taxable_from_is_date"),
        ),
        sa.ForeignKeyConstraint(
            ["year"], ["fiscal_year.year"], name=op.f("fk_fiscal_year_setting_year")
        ),
        sa.PrimaryKeyConstraint("year", name=op.f("pk_fiscal_year_setting")),
        sqlite_strict=True,
    )
    op.create_table(
        "journal_entry",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("entry_no", sa.Integer(), nullable=True),
        sa.Column("entry_date", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("adjustment_type", sa.Text(), nullable=True),
        sa.Column("target_year", sa.Integer(), nullable=True),
        sa.Column("reverses_entry_id", sa.Text(), nullable=True),
        sa.Column("corrects_entry_id", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("posted_at", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(kind = 'REVERSAL') = (reverses_entry_id IS NOT NULL)",
            name=op.f("ck_journal_entry_reversal_has_target"),
        ),
        sa.CheckConstraint(
            "(state = 'POSTED') = (entry_no IS NOT NULL) AND (state = 'POSTED') = (posted_at IS NOT NULL)",
            name=op.f("ck_journal_entry_posted_has_number"),
        ),
        sa.CheckConstraint(
            "adjustment_type IN ('DEPRECIATION', 'APPORTIONMENT', 'CONSUMPTION_TAX')",
            name=op.f("ck_journal_entry_adjustment_type_is_known"),
        ),
        sa.CheckConstraint(
            "adjustment_type IS NULL OR kind = 'ADJUSTMENT'",
            name=op.f("ck_journal_entry_adjustment_has_kind"),
        ),
        sa.CheckConstraint(
            "kind IN ('OPENING', 'NORMAL', 'ADJUSTMENT', 'REVERSAL')",
            name=op.f("ck_journal_entry_kind_is_known"),
        ),
        sa.CheckConstraint(
            "state IN ('BUILDING', 'POSTED')", name=op.f("ck_journal_entry_state_is_known")
        ),
        sa.CheckConstraint(
            "(reverses_entry_id IS NULL AND corrects_entry_id IS NULL) OR reason IS NOT NULL",
            name=op.f("ck_journal_entry_change_has_reason"),
        ),
        sa.CheckConstraint(
            "entry_date IS NULL OR date(entry_date) IS entry_date",
            name=op.f("ck_journal_entry_entry_date_is_date"),
        ),
        sa.ForeignKeyConstraint(
            ["corrects_entry_id"],
            ["journal_entry.id"],
            name=op.f("fk_journal_entry_corrects_entry_id"),
        ),
        sa.ForeignKeyConstraint(
            ["reverses_entry_id"],
            ["journal_entry.id"],
            name=op.f("fk_journal_entry_reverses_entry_id"),
        ),
        sa.ForeignKeyConstraint(["year"], ["fiscal_year.year"], name=op.f("fk_journal_entry_year")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_journal_entry")),
        sa.UniqueConstraint("corrects_entry_id", name=op.f("uq_journal_entry_corrects_entry_id")),
        sa.UniqueConstraint("reverses_entry_id", name=op.f("uq_journal_entry_reverses_entry_id")),
        sa.UniqueConstraint("year", "entry_no", name=op.f("uq_journal_entry_year_entry_no")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_journal_entry_entry_date"), "journal_entry", ["entry_date"], unique=False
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
        "import_source",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("nature", sa.Text(), nullable=False),
        sa.Column("ledger_account_code", sa.Text(), nullable=True),
        sa.Column("parent_source_id", sa.Text(), nullable=True),
        sa.Column("booking_started_on", sa.Text(), nullable=True),
        sa.Column("opened_on", sa.Text(), nullable=True),
        sa.Column("closed_on", sa.Text(), nullable=True),
        sa.Column("external_account_hash", sa.Text(), nullable=True),
        sa.Column("account_label", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(nature = 'DETAIL') = (parent_source_id IS NOT NULL)",
            name=op.f("ck_import_source_detail_has_parent"),
        ),
        sa.CheckConstraint(
            "(nature = 'LEDGER') = (booking_started_on IS NOT NULL)",
            name=op.f("ck_import_source_ledger_has_start"),
        ),
        sa.CheckConstraint(
            "(nature = 'LEDGER') = (ledger_account_code IS NOT NULL)",
            name=op.f("ck_import_source_ledger_has_account"),
        ),
        sa.CheckConstraint(
            "nature IN ('LEDGER', 'DETAIL')", name=op.f("ck_import_source_nature_is_known")
        ),
        sa.CheckConstraint(
            "booking_started_on IS NULL OR date(booking_started_on) IS booking_started_on",
            name=op.f("ck_import_source_booking_started_on_is_date"),
        ),
        sa.CheckConstraint(
            "closed_on IS NULL OR date(closed_on) IS closed_on",
            name=op.f("ck_import_source_closed_on_is_date"),
        ),
        sa.CheckConstraint(
            "opened_on IS NULL OR date(opened_on) IS opened_on",
            name=op.f("ck_import_source_opened_on_is_date"),
        ),
        sa.ForeignKeyConstraint(
            ["ledger_account_code"],
            ["account.code"],
            name=op.f("fk_import_source_ledger_account_code"),
        ),
        sa.ForeignKeyConstraint(
            ["parent_source_id"],
            ["import_source.id"],
            name=op.f("fk_import_source_parent_source_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_source")),
        sa.UniqueConstraint(
            "external_account_hash", name=op.f("uq_import_source_external_account_hash")
        ),
        sa.UniqueConstraint(
            "ledger_account_code", name=op.f("uq_import_source_ledger_account_code")
        ),
        sa.UniqueConstraint("name", name=op.f("uq_import_source_name")),
        sqlite_strict=True,
    )
    op.create_table(
        "partner",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("name_kana", sa.Text(), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("corporate_number", sa.Text(), nullable=True),
        sa.Column("default_account_code", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Integer(), nullable=False),
        sa.CheckConstraint("is_active IN (0, 1)", name=op.f("ck_partner_is_active_is_flag")),
        sa.ForeignKeyConstraint(
            ["default_account_code"], ["account.code"], name=op.f("fk_partner_default_account_code")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_partner")),
        sa.UniqueConstraint("name", name=op.f("uq_partner_name")),
        sqlite_strict=True,
    )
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
        "transaction_posting",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("transaction_id", sa.Text(), nullable=False),
        sa.Column("journal_entry_id", sa.Text(), nullable=False),
        sa.Column("is_entry_created", sa.Integer(), nullable=False),
        sa.Column("released_at", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "is_entry_created IN (0, 1)",
            name=op.f("ck_transaction_posting_is_entry_created_is_flag"),
        ),
        sa.ForeignKeyConstraint(
            ["journal_entry_id"],
            ["journal_entry.id"],
            name=op.f("fk_transaction_posting_journal_entry_id"),
        ),
        sa.ForeignKeyConstraint(
            ["transaction_id"],
            ["transaction.id"],
            name=op.f("fk_transaction_posting_transaction_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transaction_posting")),
        sqlite_strict=True,
    )
    op.create_index(
        "uq_transaction_posting_active_entry",
        "transaction_posting",
        ["journal_entry_id"],
        unique=True,
        sqlite_where=sa.text("released_at IS NULL"),
    )
    op.create_index(
        "uq_transaction_posting_active_transaction",
        "transaction_posting",
        ["transaction_id"],
        unique=True,
        sqlite_where=sa.text("released_at IS NULL"),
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
        sa.ForeignKeyConstraint(
            ["counterparty"], ["partner.id"], name=op.f("fk_document_counterparty")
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
        "journal_line",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("entry_id", sa.Text(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("side", sa.Text(), nullable=False),
        sa.Column("account_code", sa.Text(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("partner_id", sa.Text(), nullable=True),
        sa.Column("tax_category_code", sa.Text(), nullable=True),
        sa.Column("tax_date", sa.Text(), nullable=True),
        sa.Column("tax_rule_set_id", sa.Text(), nullable=True),
        sa.Column("tax_amount", sa.Integer(), nullable=True),
        sa.Column("tax_parent_line_no", sa.Integer(), nullable=True),
        sa.Column("invoice_status", sa.Text(), nullable=True),
        sa.Column("simplified_category", sa.Text(), nullable=True),
        sa.Column("settles_line_id", sa.Text(), nullable=True),
        sa.Column("memo", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "invoice_status IN ('QUALIFIED', 'LEDGER_ONLY', 'TRANSITIONAL', 'NONE')",
            name=op.f("ck_journal_line_invoice_status_is_known"),
        ),
        sa.CheckConstraint(
            "side IN ('DEBIT', 'CREDIT')", name=op.f("ck_journal_line_side_is_known")
        ),
        sa.CheckConstraint(
            "(tax_category_code IS NULL) = (tax_date IS NULL)",
            name=op.f("ck_journal_line_tax_has_date"),
        ),
        sa.CheckConstraint(
            "(tax_rule_set_id IS NULL) = (tax_amount IS NULL)",
            name=op.f("ck_journal_line_tax_has_amount"),
        ),
        sa.CheckConstraint(
            "amount IS NULL OR amount > 0", name=op.f("ck_journal_line_amount_is_positive")
        ),
        sa.CheckConstraint(
            "tax_date IS NULL OR date(tax_date) IS tax_date",
            name=op.f("ck_journal_line_tax_date_is_date"),
        ),
        sa.ForeignKeyConstraint(
            ["account_code"], ["account.code"], name=op.f("fk_journal_line_account_code")
        ),
        sa.ForeignKeyConstraint(
            ["entry_id"], ["journal_entry.id"], name=op.f("fk_journal_line_entry_id")
        ),
        sa.ForeignKeyConstraint(
            ["partner_id"], ["partner.id"], name=op.f("fk_journal_line_partner_id")
        ),
        sa.ForeignKeyConstraint(
            ["settles_line_id"], ["journal_line.id"], name=op.f("fk_journal_line_settles_line_id")
        ),
        sa.ForeignKeyConstraint(
            ["tax_category_code"],
            ["tax_category.code"],
            name=op.f("fk_journal_line_tax_category_code"),
        ),
        sa.ForeignKeyConstraint(
            ["tax_rule_set_id"], ["tax_rule_set.id"], name=op.f("fk_journal_line_tax_rule_set_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_journal_line")),
        sa.UniqueConstraint("entry_id", "line_no", name=op.f("uq_journal_line_entry_id_line_no")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_journal_line_account_code"), "journal_line", ["account_code"], unique=False
    )
    op.create_index(
        op.f("ix_journal_line_partner_id"), "journal_line", ["partner_id"], unique=False
    )
    op.create_index(
        op.f("ix_journal_line_settles_line_id"), "journal_line", ["settles_line_id"], unique=False
    )
    op.create_table(
        "partner_alias",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("partner_id", sa.Text(), nullable=False),
        sa.Column("alias", sa.Text(), nullable=False),
        sa.Column("alias_norm", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["partner_id"], ["partner.id"], name=op.f("fk_partner_alias_partner_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_partner_alias")),
        sa.UniqueConstraint("alias_norm", name=op.f("uq_partner_alias_alias_norm")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_partner_alias_partner_id"), "partner_alias", ["partner_id"], unique=False
    )
    op.create_table(
        "partner_invoice_registration",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("partner_id", sa.Text(), nullable=False),
        sa.Column("registration_no", sa.Text(), nullable=False),
        sa.Column("valid_from", sa.Text(), nullable=False),
        sa.Column("valid_to", sa.Text(), server_default="9999-12-31", nullable=False),
        sa.CheckConstraint(
            "valid_from <= valid_to", name=op.f("ck_partner_invoice_registration_period_is_ordered")
        ),
        sa.CheckConstraint(
            "valid_from IS NULL OR date(valid_from) IS valid_from",
            name=op.f("ck_partner_invoice_registration_valid_from_is_date"),
        ),
        sa.CheckConstraint(
            "valid_to IS NULL OR date(valid_to) IS valid_to",
            name=op.f("ck_partner_invoice_registration_valid_to_is_date"),
        ),
        sa.ForeignKeyConstraint(
            ["partner_id"], ["partner.id"], name=op.f("fk_partner_invoice_registration_partner_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_partner_invoice_registration")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_partner_invoice_registration_partner_id"),
        "partner_invoice_registration",
        ["partner_id"],
        unique=False,
    )
    op.create_table(
        "posting_rule",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("source_id", sa.Text(), nullable=True),
        sa.Column("direction", sa.Text(), nullable=True),
        sa.Column("kind_code", sa.Text(), nullable=True),
        sa.Column("counterparty_pattern", sa.Text(), nullable=True),
        sa.Column("min_amount", sa.Integer(), nullable=True),
        sa.Column("max_amount", sa.Integer(), nullable=True),
        sa.Column("account_code", sa.Text(), nullable=False),
        sa.Column("partner_id", sa.Text(), nullable=True),
        sa.Column("tax_category_code", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("auto_post", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Integer(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "direction IN ('IN', 'OUT')", name=op.f("ck_posting_rule_direction_is_known")
        ),
        sa.CheckConstraint(
            "kind_code IN ('CASH', 'TRANSFER', 'DIRECT_DEBIT', 'OTHER', 'CORRECTION')",
            name=op.f("ck_posting_rule_kind_code_is_known"),
        ),
        sa.CheckConstraint("auto_post IN (0, 1)", name=op.f("ck_posting_rule_auto_post_is_flag")),
        sa.CheckConstraint("is_active IN (0, 1)", name=op.f("ck_posting_rule_is_active_is_flag")),
        sa.CheckConstraint(
            "max_amount IS NULL OR max_amount > 0",
            name=op.f("ck_posting_rule_max_amount_is_positive"),
        ),
        sa.CheckConstraint(
            "min_amount IS NULL OR max_amount IS NULL OR min_amount <= max_amount",
            name=op.f("ck_posting_rule_amounts_are_ordered"),
        ),
        sa.CheckConstraint(
            "min_amount IS NULL OR min_amount > 0",
            name=op.f("ck_posting_rule_min_amount_is_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["account_code"], ["account.code"], name=op.f("fk_posting_rule_account_code")
        ),
        sa.ForeignKeyConstraint(
            ["partner_id"], ["partner.id"], name=op.f("fk_posting_rule_partner_id")
        ),
        sa.ForeignKeyConstraint(
            ["source_id"], ["import_source.id"], name=op.f("fk_posting_rule_source_id")
        ),
        sa.ForeignKeyConstraint(
            ["tax_category_code"],
            ["tax_category.code"],
            name=op.f("fk_posting_rule_tax_category_code"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_posting_rule")),
        sqlite_strict=True,
    )
    op.create_table(
        "source_line",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("line_date", sa.Text(), nullable=False),
        sa.Column("direction", sa.Text(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("balance_amount", sa.Integer(), nullable=True),
        sa.Column("identity_key", sa.Text(), nullable=False),
        sa.Column("occurrence_no", sa.Integer(), nullable=False),
        sa.Column("kind_code", sa.Text(), nullable=False),
        sa.Column("counterparty_raw", sa.Text(), nullable=True),
        sa.Column("counterparty_norm", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("original_amount", sa.Text(), nullable=True),
        sa.Column("original_currency", sa.Text(), nullable=True),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("superseded_by_id", sa.Text(), nullable=True),
        sa.Column("excluded_at", sa.Text(), nullable=True),
        sa.Column("excluded_reason", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "direction IN ('IN', 'OUT')", name=op.f("ck_source_line_direction_is_known")
        ),
        sa.CheckConstraint(
            "kind_code IN ('CASH', 'TRANSFER', 'DIRECT_DEBIT', 'OTHER', 'CORRECTION')",
            name=op.f("ck_source_line_kind_code_is_known"),
        ),
        sa.CheckConstraint(
            "state IN ('CONFIRMED', 'PENDING', 'SUPERSEDED')",
            name=op.f("ck_source_line_state_is_known"),
        ),
        sa.CheckConstraint(
            "(excluded_at IS NULL) = (excluded_reason IS NULL)",
            name=op.f("ck_source_line_exclusion_has_reason"),
        ),
        sa.CheckConstraint(
            "amount IS NULL OR amount > 0", name=op.f("ck_source_line_amount_is_positive")
        ),
        sa.CheckConstraint(
            "line_date IS NULL OR date(line_date) IS line_date",
            name=op.f("ck_source_line_line_date_is_date"),
        ),
        sa.ForeignKeyConstraint(
            ["source_id"], ["import_source.id"], name=op.f("fk_source_line_source_id")
        ),
        sa.ForeignKeyConstraint(
            ["superseded_by_id"], ["source_line.id"], name=op.f("fk_source_line_superseded_by_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_line")),
        sa.UniqueConstraint(
            "source_id",
            "identity_key",
            "occurrence_no",
            name=op.f("uq_source_line_source_id_identity_key_occurrence_no"),
        ),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_source_line_counterparty_norm"), "source_line", ["counterparty_norm"], unique=False
    )
    op.create_index(
        op.f("ix_source_line_source_id_line_date"),
        "source_line",
        ["source_id", "line_date"],
        unique=False,
    )
    op.create_table(
        "document_link",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("document_id", sa.Text(), nullable=False),
        sa.Column("journal_entry_id", sa.Text(), nullable=True),
        sa.Column("linked_at", sa.Text(), nullable=False),
        sa.Column("linked_by", sa.Text(), nullable=False),
        sa.Column("unlinked_at", sa.Text(), nullable=True),
        sa.Column("unlinked_by", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(journal_entry_id IS NOT NULL) = 1", name=op.f("ck_document_link_has_one_target")
        ),
        sa.CheckConstraint(
            "(unlinked_at IS NULL) = (unlinked_by IS NULL)",
            name=op.f("ck_document_link_unlink_has_actor"),
        ),
        sa.ForeignKeyConstraint(
            ["document_id"], ["document.id"], name=op.f("fk_document_link_document_id")
        ),
        sa.ForeignKeyConstraint(
            ["journal_entry_id"],
            ["journal_entry.id"],
            name=op.f("fk_document_link_journal_entry_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_link")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_document_link_document_id"), "document_link", ["document_id"], unique=False
    )
    op.create_index(
        "uq_document_link_active_entry",
        "document_link",
        ["document_id", "journal_entry_id"],
        unique=True,
        sqlite_where=sa.text("unlinked_at IS NULL"),
    )
    op.create_table(
        "import_file",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("document_id", sa.Text(), nullable=False),
        sa.Column("format", sa.Text(), nullable=False),
        sa.Column("period_from", sa.Text(), nullable=False),
        sa.Column("period_to", sa.Text(), nullable=False),
        sa.Column("exported_on", sa.Text(), nullable=False),
        sa.Column("opening_amount", sa.Integer(), nullable=True),
        sa.Column("closing_amount", sa.Integer(), nullable=True),
        sa.Column("new_count", sa.Integer(), nullable=False),
        sa.Column("duplicate_count", sa.Integer(), nullable=False),
        sa.Column("imported_at", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "exported_on IS NULL OR date(exported_on) IS exported_on",
            name=op.f("ck_import_file_exported_on_is_date"),
        ),
        sa.CheckConstraint(
            "period_from <= period_to", name=op.f("ck_import_file_period_is_ordered")
        ),
        sa.CheckConstraint(
            "period_from IS NULL OR date(period_from) IS period_from",
            name=op.f("ck_import_file_period_from_is_date"),
        ),
        sa.CheckConstraint(
            "period_to IS NULL OR date(period_to) IS period_to",
            name=op.f("ck_import_file_period_to_is_date"),
        ),
        sa.ForeignKeyConstraint(
            ["document_id"], ["document.id"], name=op.f("fk_import_file_document_id")
        ),
        sa.ForeignKeyConstraint(
            ["source_id"], ["import_source.id"], name=op.f("fk_import_file_source_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_file")),
        sa.UniqueConstraint("document_id", name=op.f("uq_import_file_document_id")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_import_file_source_id_period_from"),
        "import_file",
        ["source_id", "period_from"],
        unique=False,
    )
    op.create_table(
        "transaction_link",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("transaction_id", sa.Text(), nullable=False),
        sa.Column("source_line_id", sa.Text(), nullable=False),
        sa.Column("linked_at", sa.Text(), nullable=False),
        sa.Column("linked_by", sa.Text(), nullable=False),
        sa.Column("unlinked_at", sa.Text(), nullable=True),
        sa.Column("unlinked_by", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(unlinked_at IS NULL) = (unlinked_by IS NULL)",
            name=op.f("ck_transaction_link_unlink_has_actor"),
        ),
        sa.ForeignKeyConstraint(
            ["source_line_id"], ["source_line.id"], name=op.f("fk_transaction_link_source_line_id")
        ),
        sa.ForeignKeyConstraint(
            ["transaction_id"], ["transaction.id"], name=op.f("fk_transaction_link_transaction_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transaction_link")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_transaction_link_transaction_id"),
        "transaction_link",
        ["transaction_id"],
        unique=False,
    )
    op.create_index(
        "uq_transaction_link_active_line",
        "transaction_link",
        ["source_line_id"],
        unique=True,
        sqlite_where=sa.text("unlinked_at IS NULL"),
    )
    op.create_table(
        "source_line_origin",
        sa.Column("import_file_id", sa.Text(), nullable=False),
        sa.Column("row_no", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("source_line_id", sa.Text(), nullable=False),
        sa.Column("raw_json", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["import_file_id"],
            ["import_file.id"],
            name=op.f("fk_source_line_origin_import_file_id"),
        ),
        sa.ForeignKeyConstraint(
            ["source_line_id"],
            ["source_line.id"],
            name=op.f("fk_source_line_origin_source_line_id"),
        ),
        sa.PrimaryKeyConstraint("import_file_id", "row_no", name=op.f("pk_source_line_origin")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_source_line_origin_source_line_id"),
        "source_line_origin",
        ["source_line_id"],
        unique=False,
    )
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    raise NotImplementedError("戻すときは、バックアップから復元する")
