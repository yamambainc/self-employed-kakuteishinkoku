"""消費税の計算に要る設定と、棚卸資産の調整"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

# 値の検査も付けるため、SQL で足す
COLUMNS = (
    "has_taxable_election INTEGER DEFAULT 0 NOT NULL "
    "CONSTRAINT ck_fiscal_year_setting_has_taxable_election_is_flag "
    "CHECK (has_taxable_election IN (0, 1))",
    "is_exemption_restricted INTEGER DEFAULT 0 NOT NULL "
    "CONSTRAINT ck_fiscal_year_setting_is_exemption_restricted_is_flag "
    "CHECK (is_exemption_restricted IN (0, 1))",
    "specified_period_salary_amount INTEGER",
    "tax_accrued_in TEXT DEFAULT 'THIS_YEAR' NOT NULL "
    "CONSTRAINT ck_fiscal_year_setting_tax_accrued_in_is_known "
    "CHECK (tax_accrued_in IN ('THIS_YEAR', 'NEXT_YEAR'))",
)

# トリガーとビュー。後の版で定義が変わっても、この版の内容を保つために、文字列のまま置く
STATEMENTS = (
    "DROP VIEW posted_line",
    "CREATE VIEW posted_line AS SELECT l.*, e.year, e.entry_no, e.entry_date, e.kind, coalesce(o.kind, e.kind) AS base_kind, e.description, e.posted_at, e.reverses_entry_id, CASE l.side WHEN 'DEBIT' THEN l.amount ELSE -l.amount END AS signed_amount, l.amount + coalesce(t.amount, 0) AS gross_amount FROM journal_line l JOIN journal_entry e ON e.id = l.entry_id LEFT JOIN journal_line t ON t.entry_id = l.entry_id AND t.tax_parent_line_no = l.line_no LEFT JOIN journal_entry o ON o.id = e.reverses_entry_id WHERE e.state = 'POSTED'",
    "CREATE TRIGGER inventory_adjustment_insert_closed_year BEFORE INSERT ON inventory_adjustment FOR EACH ROW WHEN (SELECT state FROM fiscal_year WHERE year = NEW.year) = 'CLOSED' BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END",
    "CREATE TRIGGER inventory_adjustment_update_closed_year BEFORE UPDATE ON inventory_adjustment FOR EACH ROW WHEN (SELECT state FROM fiscal_year WHERE year = OLD.year) = 'CLOSED' BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END",
    "CREATE TRIGGER inventory_adjustment_delete_closed_year BEFORE DELETE ON inventory_adjustment FOR EACH ROW WHEN (SELECT state FROM fiscal_year WHERE year = OLD.year) = 'CLOSED' BEGIN SELECT RAISE(ABORT, 'year_is_closed'); END",
    "CREATE TRIGGER inventory_adjustment_no_replace_insert BEFORE INSERT ON inventory_adjustment FOR EACH ROW WHEN EXISTS (SELECT 1 FROM inventory_adjustment o WHERE o.rowid = NEW.rowid OR ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'inventory_adjustment_already_exists'); END",
    "CREATE TRIGGER inventory_adjustment_no_replace_update BEFORE UPDATE ON inventory_adjustment FOR EACH ROW WHEN EXISTS (SELECT 1 FROM inventory_adjustment o WHERE o.rowid <> OLD.rowid AND ((o.id = NEW.id))) BEGIN SELECT RAISE(ABORT, 'inventory_adjustment_already_exists'); END",
)


def upgrade() -> None:
    op.create_table(
        "inventory_adjustment",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("cost_amount", sa.Integer(), nullable=False),
        sa.Column("rate_kind", sa.Text(), nullable=False),
        sa.Column("purchased_on", sa.Text(), nullable=False),
        sa.Column("is_transitional", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "kind IN ('OPENING', 'CLOSING')", name=op.f("ck_inventory_adjustment_kind_is_known")
        ),
        sa.CheckConstraint(
            "rate_kind IN ('STANDARD', 'REDUCED_FOOD', 'REDUCED_NEWSPAPER')",
            name=op.f("ck_inventory_adjustment_rate_kind_is_known"),
        ),
        sa.CheckConstraint(
            "cost_amount IS NULL OR cost_amount > 0",
            name=op.f("ck_inventory_adjustment_cost_amount_is_positive"),
        ),
        sa.CheckConstraint(
            "is_transitional IN (0, 1)",
            name=op.f("ck_inventory_adjustment_is_transitional_is_flag"),
        ),
        sa.CheckConstraint(
            "purchased_on IS NULL OR date(purchased_on) IS purchased_on",
            name=op.f("ck_inventory_adjustment_purchased_on_is_date"),
        ),
        sa.ForeignKeyConstraint(
            ["year"], ["fiscal_year.year"], name=op.f("fk_inventory_adjustment_year")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_adjustment")),
        sqlite_strict=True,
    )
    op.create_index(
        op.f("ix_inventory_adjustment_year"), "inventory_adjustment", ["year"], unique=False
    )
    for column in COLUMNS:
        op.execute(f"ALTER TABLE fiscal_year_setting ADD COLUMN {column}")
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    raise NotImplementedError("戻すときは、バックアップから復元する")
