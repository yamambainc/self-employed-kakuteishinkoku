"""請求、消込の表と、仕訳行の決まりを足す"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

# トリガーとビュー。後の版で定義が変わっても、この版の内容を保つために、文字列のまま置く
STATEMENTS = (
    "CREATE TRIGGER invoice_allocated_is_fixed BEFORE UPDATE ON invoice FOR EACH ROW WHEN (NEW.partner_id IS NOT OLD.partner_id OR NEW.accrual_date IS NOT OLD.accrual_date OR NEW.total_amount IS NOT OLD.total_amount OR (NEW.voided_at IS NOT NULL AND OLD.voided_at IS NULL)) AND (SELECT coalesce(sum(a.cash_amount + a.withholding_amount + a.fee_amount + a.bad_debt_amount), 0) FROM settlement_allocation a JOIN settlement s ON s.id = a.settlement_id WHERE a.invoice_id = OLD.id AND s.voided_at IS NULL) > 0 BEGIN SELECT RAISE(ABORT, 'invoice_has_settlements'); END",
    "CREATE TRIGGER invoice_no_delete BEFORE DELETE ON invoice FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'invoice_is_not_deletable'); END",
    "CREATE TRIGGER invoice_fixed_columns BEFORE UPDATE ON invoice FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.created_at IS NOT OLD.created_at OR NEW.actor IS NOT OLD.actor BEGIN SELECT RAISE(ABORT, 'invoice_is_fixed'); END",
    "CREATE TRIGGER invoice_closed BEFORE UPDATE ON invoice FOR EACH ROW WHEN OLD.voided_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'invoice_is_closed'); END",
    "CREATE TRIGGER settlement_no_delete BEFORE DELETE ON settlement FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'settlement_is_not_deletable'); END",
    "CREATE TRIGGER settlement_fixed_columns BEFORE UPDATE ON settlement FOR EACH ROW WHEN NEW.id IS NOT OLD.id OR NEW.transaction_id IS NOT OLD.transaction_id OR NEW.settled_on IS NOT OLD.settled_on OR NEW.journal_entry_id IS NOT OLD.journal_entry_id OR NEW.created_at IS NOT OLD.created_at OR NEW.actor IS NOT OLD.actor BEGIN SELECT RAISE(ABORT, 'settlement_is_fixed'); END",
    "CREATE TRIGGER settlement_closed BEFORE UPDATE ON settlement FOR EACH ROW WHEN OLD.voided_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'settlement_is_closed'); END",
    "CREATE TRIGGER settlement_allocation_within_balance BEFORE INSERT ON settlement_allocation FOR EACH ROW WHEN NOT EXISTS (SELECT 1 FROM invoice i WHERE i.id = NEW.invoice_id AND i.voided_at IS NULL AND (SELECT coalesce(sum(a.cash_amount + a.withholding_amount + a.fee_amount + a.bad_debt_amount), 0) FROM settlement_allocation a JOIN settlement s ON s.id = a.settlement_id WHERE a.invoice_id = i.id AND s.voided_at IS NULL) + NEW.cash_amount + NEW.withholding_amount + NEW.fee_amount + NEW.bad_debt_amount <= i.total_amount) BEGIN SELECT RAISE(ABORT, 'invoice_is_over_allocated'); END",
    "CREATE TRIGGER settlement_allocation_no_update BEFORE UPDATE ON settlement_allocation FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'settlement_allocation_is_append_only'); END",
    "CREATE TRIGGER settlement_allocation_no_delete BEFORE DELETE ON settlement_allocation FOR EACH ROW BEGIN SELECT RAISE(ABORT, 'settlement_allocation_is_append_only'); END",
    "CREATE TRIGGER invoice_no_replace_insert BEFORE INSERT ON invoice FOR EACH ROW WHEN EXISTS (SELECT 1 FROM invoice o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.journal_entry_id = NEW.journal_entry_id) OR (o.partner_id = NEW.partner_id AND o.invoice_no = NEW.invoice_no AND o.voided_at IS NULL AND NEW.voided_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'invoice_already_exists'); END",
    "CREATE TRIGGER invoice_no_replace_update BEFORE UPDATE ON invoice FOR EACH ROW WHEN EXISTS (SELECT 1 FROM invoice o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.journal_entry_id = NEW.journal_entry_id) OR (o.partner_id = NEW.partner_id AND o.invoice_no = NEW.invoice_no AND o.voided_at IS NULL AND NEW.voided_at IS NULL))) BEGIN SELECT RAISE(ABORT, 'invoice_already_exists'); END",
    "CREATE TRIGGER settlement_no_replace_insert BEFORE INSERT ON settlement FOR EACH ROW WHEN EXISTS (SELECT 1 FROM settlement o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id) OR (o.journal_entry_id = NEW.journal_entry_id))) BEGIN SELECT RAISE(ABORT, 'settlement_already_exists'); END",
    "CREATE TRIGGER settlement_no_replace_update BEFORE UPDATE ON settlement FOR EACH ROW WHEN EXISTS (SELECT 1 FROM settlement o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id) OR (o.journal_entry_id = NEW.journal_entry_id))) BEGIN SELECT RAISE(ABORT, 'settlement_already_exists'); END",
    "CREATE TRIGGER settlement_allocation_no_replace_insert BEFORE INSERT ON settlement_allocation FOR EACH ROW WHEN EXISTS (SELECT 1 FROM settlement_allocation o WHERE o.rowid = NEW.rowid OR ((o.settlement_id = NEW.settlement_id AND o.invoice_id = NEW.invoice_id))) BEGIN SELECT RAISE(ABORT, 'settlement_allocation_already_exists'); END",
    "CREATE TRIGGER settlement_allocation_no_replace_update BEFORE UPDATE ON settlement_allocation FOR EACH ROW WHEN EXISTS (SELECT 1 FROM settlement_allocation o WHERE o.rowid <> OLD.rowid AND ((o.settlement_id = NEW.settlement_id AND o.invoice_id = NEW.invoice_id))) BEGIN SELECT RAISE(ABORT, 'settlement_allocation_already_exists'); END",
)


def upgrade() -> None:
    op.create_table(
        "settlement",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("transaction_id", sa.Text(), nullable=True),
        sa.Column("settled_on", sa.Text(), nullable=False),
        sa.Column("journal_entry_id", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("voided_at", sa.Text(), nullable=True),
        sa.Column("void_reason", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(voided_at IS NULL) = (void_reason IS NULL)",
            name=op.f("ck_settlement_void_has_reason"),
        ),
        sa.CheckConstraint(
            "settled_on IS NULL OR date(settled_on) IS settled_on",
            name=op.f("ck_settlement_settled_on_is_date"),
        ),
        sa.ForeignKeyConstraint(
            ["journal_entry_id"], ["journal_entry.id"], name=op.f("fk_settlement_journal_entry_id")
        ),
        sa.ForeignKeyConstraint(
            ["transaction_id"], ["transaction.id"], name=op.f("fk_settlement_transaction_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_settlement")),
        sa.UniqueConstraint("journal_entry_id", name=op.f("uq_settlement_journal_entry_id")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_settlement_transaction_id"), "settlement", ["transaction_id"], unique=False
    )
    op.create_table(
        "invoice",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("partner_id", sa.Text(), nullable=False),
        sa.Column("invoice_no", sa.Text(), nullable=True),
        sa.Column("accrual_date", sa.Text(), nullable=False),
        sa.Column("total_amount", sa.Integer(), nullable=False),
        sa.Column("withholding_amount", sa.Integer(), nullable=False),
        sa.Column("journal_entry_id", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("voided_at", sa.Text(), nullable=True),
        sa.Column("void_reason", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(voided_at IS NULL) = (void_reason IS NULL)", name=op.f("ck_invoice_void_has_reason")
        ),
        sa.CheckConstraint(
            "accrual_date IS NULL OR date(accrual_date) IS accrual_date",
            name=op.f("ck_invoice_accrual_date_is_date"),
        ),
        sa.CheckConstraint(
            "total_amount IS NULL OR total_amount > 0",
            name=op.f("ck_invoice_total_amount_is_positive"),
        ),
        sa.CheckConstraint(
            "withholding_amount >= 0 AND withholding_amount <= total_amount",
            name=op.f("ck_invoice_withholding_is_part"),
        ),
        sa.ForeignKeyConstraint(
            ["journal_entry_id"], ["journal_entry.id"], name=op.f("fk_invoice_journal_entry_id")
        ),
        sa.ForeignKeyConstraint(["partner_id"], ["partner.id"], name=op.f("fk_invoice_partner_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invoice")),
        sa.UniqueConstraint("journal_entry_id", name=op.f("uq_invoice_journal_entry_id")),
        sqlite_strict=True,
    )
    op.create_index(op.f("ix_invoice_accrual_date"), "invoice", ["accrual_date"], unique=False)
    op.create_index(
        "uq_invoice_active_number",
        "invoice",
        ["partner_id", "invoice_no"],
        unique=True,
        sqlite_where=sa.text("voided_at IS NULL"),
    )
    op.create_table(
        "settlement_allocation",
        sa.Column("settlement_id", sa.Text(), nullable=False),
        sa.Column("invoice_id", sa.Text(), nullable=False),
        sa.Column("cash_amount", sa.Integer(), nullable=False),
        sa.Column("withholding_amount", sa.Integer(), nullable=False),
        sa.Column("fee_amount", sa.Integer(), nullable=False),
        sa.Column("bad_debt_amount", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "min(cash_amount, withholding_amount, fee_amount, bad_debt_amount) >= 0 AND cash_amount + withholding_amount + fee_amount + bad_debt_amount > 0",
            name=op.f("ck_settlement_allocation_amounts_are_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id"], ["invoice.id"], name=op.f("fk_settlement_allocation_invoice_id")
        ),
        sa.ForeignKeyConstraint(
            ["settlement_id"],
            ["settlement.id"],
            name=op.f("fk_settlement_allocation_settlement_id"),
        ),
        sa.PrimaryKeyConstraint(
            "settlement_id", "invoice_id", name=op.f("pk_settlement_allocation")
        ),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_settlement_allocation_invoice_id"),
        "settlement_allocation",
        ["invoice_id"],
        unique=False,
    )
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    raise NotImplementedError("戻すときは、バックアップから復元する")
