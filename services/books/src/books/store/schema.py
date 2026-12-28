"""決算サービスのテーブルの定義。

列の意味は docs/design/books/data-model に書く。
"""

import taxrules
from service_platform.columns import (
    append_only,
    closable,
    date_check,
    fixed_columns,
    id_column,
    one_of,
    period_columns,
    reject,
    reject_replace,
)
from service_platform.columns import reject_overlap as _overlap
from service_platform.tables import NAMING, define_tables
from service_platform.tables import triggers as platform_triggers
from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Table,
    Text,
    UniqueConstraint,
    column,
    table,
    text,
)
from sqlalchemy.schema import SchemaItem

metadata = MetaData(naming_convention=NAMING)
_tax_rules = taxrules.define_tables(metadata)


def _table(name: str, *items: SchemaItem) -> Table:
    return Table(name, metadata, *items, sqlite_strict=True)


def _text(name: str, *items: SchemaItem, nullable: bool = False) -> Column[str]:
    return Column(name, Text, *items, nullable=nullable)


def _integer(name: str, *items: SchemaItem, nullable: bool = False) -> Column[int]:
    return Column(name, Integer, *items, nullable=nullable)


def _flag(name: str, *, default: int | None = None) -> tuple[SchemaItem, ...]:
    """default は、後の版で足した列の、前からある行の値。"""
    server_default = None if default is None else text(str(default))
    column = Column(name, Integer, nullable=False, server_default=server_default)
    return column, CheckConstraint(f"{name} IN (0, 1)", name=f"{name}_is_flag")


def _positive(name: str) -> CheckConstraint:
    return CheckConstraint(f"{name} IS NULL OR {name} > 0", name=f"{name}_is_positive")


# 年分

fiscal_year = _table(
    "fiscal_year",
    Column("year", Integer, primary_key=True, autoincrement=False),
    _text("state"),
    _text("book_start_date"),
    *_flag("is_opening_year"),
    _text("closed_business_on", nullable=True),
    one_of("state", ("OPEN", "CLOSED")),
    date_check("book_start_date"),
    date_check("closed_business_on"),
    CheckConstraint("substr(book_start_date, 1, 4) = CAST(year AS TEXT)", name="starts_in_year"),
)

fiscal_year_event = _table(
    "fiscal_year_event",
    id_column(),
    _integer("year", ForeignKey("fiscal_year.year")),
    _text("kind"),
    _text("reason", nullable=True),
    _text("actor"),
    _text("occurred_at"),
    one_of("kind", ("CLOSE", "REOPEN")),
    CheckConstraint("kind = 'CLOSE' OR reason IS NOT NULL", name="reopen_has_reason"),
)

fiscal_year_setting = _table(
    "fiscal_year_setting",
    Column("year", Integer, ForeignKey("fiscal_year.year"), primary_key=True, autoincrement=False),
    _text("return_type"),
    _text("consumption_tax_method"),
    _text("consumption_tax_special_code", nullable=True),
    _text("taxable_from", nullable=True),
    _integer("base_period_sales_amount", nullable=True),
    _integer("specified_period_sales_amount", nullable=True),
    _integer("interim_national_amount", nullable=True),
    _integer("interim_local_amount", nullable=True),
    _text("simplified_category", nullable=True),
    _text("tax_accounting"),
    _text("invoice_registration_no", nullable=True),
    _text("invoice_registered_on", nullable=True),
    # 課税事業者選択届出書の効力があるか、免税事業者になれない年か
    *_flag("has_taxable_election", default=0),
    *_flag("is_exemption_restricted", default=0),
    _integer("specified_period_salary_amount", nullable=True),
    # 税込経理で、納付する消費税をどの年に計上するか
    Column("tax_accrued_in", Text, nullable=False, server_default="THIS_YEAR"),
    one_of("tax_accrued_in", ("THIS_YEAR", "NEXT_YEAR")),
    one_of("return_type", ("BLUE", "WHITE")),
    one_of("consumption_tax_method", ("EXEMPT", "SIMPLIFIED", "STANDARD")),
    one_of("tax_accounting", ("INCLUDED", "EXCLUDED")),
    date_check("taxable_from"),
    date_check("invoice_registered_on"),
    CheckConstraint(
        "consumption_tax_method <> 'EXEMPT' OR tax_accounting = 'INCLUDED'",
        name="exempt_is_tax_included",
    ),
    CheckConstraint(
        "consumption_tax_method = 'EXEMPT' OR taxable_from IS NOT NULL", name="taxable_has_start"
    ),
)

inventory_adjustment = _table(
    "inventory_adjustment",
    id_column(),
    _integer("year", ForeignKey("fiscal_year.year")),
    # 課税事業者になった日の前日の在庫か、翌年に免税になる年の期末の在庫か
    _text("kind"),
    _text("description"),
    _integer("cost_amount"),
    _text("rate_kind"),
    _text("purchased_on"),
    *_flag("is_transitional"),
    _text("created_at"),
    _text("actor"),
    one_of("kind", ("OPENING", "CLOSING")),
    one_of("rate_kind", ("STANDARD", "REDUCED_FOOD", "REDUCED_NEWSPAPER")),
    date_check("purchased_on"),
    _positive("cost_amount"),
    Index(None, "year"),
)

fiscal_year_confirmation = _table(
    "fiscal_year_confirmation",
    id_column(),
    _integer("year", ForeignKey("fiscal_year.year")),
    _text("code"),
    _text("answer"),
    _text("confirmed_at"),
    _text("actor"),
    _text("invalidated_at", nullable=True),
    one_of(
        "code",
        (
            "COPIED_SETTINGS",
            "PRIOR_TAXABLE_PERIOD",
            "OTHER_TAXABLE_SALES",
            "BLUE_RETURN_APPROVAL",
            "CONSUMPTION_TAX_NOTICE",
        ),
    ),
    one_of("answer", ("YES", "NO", "NONE", "EXISTS")),
    CheckConstraint(
        "(code = 'OTHER_TAXABLE_SALES') = (answer IN ('NONE', 'EXISTS'))", name="answer_fits_code"
    ),
    Index(
        "uq_fiscal_year_confirmation_active",
        "year",
        "code",
        unique=True,
        sqlite_where=Column("invalidated_at", Text).is_(None),
    ),
)

# 勘定科目と取引先

tax_category = _table(
    "tax_category",
    Column("code", Text, primary_key=True, nullable=False),
    _text("name"),
    _text("side"),
    _text("treatment"),
    _text("rate_kind", nullable=True),
    _integer("sort_order"),
    one_of(
        "side",
        ("SALE", "SALE_RETURN", "PURCHASE", "PURCHASE_RETURN", "BAD_DEBT", "BAD_DEBT_RECOVERY"),
    ),
    one_of("treatment", ("TAXABLE", "EXPORT", "EXEMPT", "OUT_OF_SCOPE")),
    one_of("rate_kind", ("STANDARD", "REDUCED_FOOD", "REDUCED_NEWSPAPER")),
    CheckConstraint("(treatment = 'TAXABLE') = (rate_kind IS NOT NULL)", name="taxable_has_rate"),
)

account = _table(
    "account",
    Column("code", Text, primary_key=True, nullable=False),
    _text("name"),
    _text("category"),
    _text("report_line"),
    _text("default_tax_category", ForeignKey("tax_category.code"), nullable=True),
    _text("system_role", nullable=True),
    *_flag("is_active"),
    _integer("sort_order"),
    one_of("category", ("ASSET", "LIABILITY", "EQUITY", "REVENUE", "EXPENSE")),
    UniqueConstraint("name"),
    UniqueConstraint("system_role"),
)

partner = _table(
    "partner",
    id_column(),
    _text("name"),
    _text("name_kana", nullable=True),
    _text("address", nullable=True),
    _text("corporate_number", nullable=True),
    _text("default_account_code", ForeignKey("account.code"), nullable=True),
    *_flag("is_active"),
    UniqueConstraint("name"),
)

partner_alias = _table(
    "partner_alias",
    id_column(),
    _text("partner_id", ForeignKey("partner.id")),
    _text("alias"),
    _text("alias_norm"),
    UniqueConstraint("alias_norm"),
    Index(None, "partner_id"),
)

partner_invoice_registration = _table(
    "partner_invoice_registration",
    id_column(),
    _text("partner_id", ForeignKey("partner.id")),
    _text("registration_no"),
    *period_columns(),
    Index(None, "partner_id"),
)

platform = define_tables(metadata, counterparty="partner.id")
audit_log = platform.audit_log
idempotency_key = platform.idempotency_key
document = platform.document

# 明細の取込

import_source = _table(
    "import_source",
    id_column(),
    _text("name"),
    _text("nature"),
    _text("ledger_account_code", ForeignKey("account.code"), nullable=True),
    _text("parent_source_id", ForeignKey("import_source.id"), nullable=True),
    _text("booking_started_on", nullable=True),
    _text("opened_on", nullable=True),
    _text("closed_on", nullable=True),
    _text("external_account_hash", nullable=True),
    _text("account_label", nullable=True),
    one_of("nature", ("LEDGER", "DETAIL")),
    date_check("booking_started_on"),
    date_check("opened_on"),
    date_check("closed_on"),
    CheckConstraint(
        "(nature = 'LEDGER') = (ledger_account_code IS NOT NULL)", name="ledger_has_account"
    ),
    CheckConstraint(
        "(nature = 'LEDGER') = (booking_started_on IS NOT NULL)", name="ledger_has_start"
    ),
    CheckConstraint(
        "(nature = 'DETAIL') = (parent_source_id IS NOT NULL)", name="detail_has_parent"
    ),
    UniqueConstraint("name"),
    UniqueConstraint("ledger_account_code"),
    UniqueConstraint("external_account_hash"),
)

# 残高を持たない形式の取込元の、利用者が確かめた残高
source_balance_confirmation = _table(
    "source_balance_confirmation",
    id_column(),
    _text("source_id", ForeignKey("import_source.id")),
    _text("covered_from"),
    _text("as_of"),
    _integer("amount"),
    _text("confirmed_at"),
    _text("actor"),
    date_check("covered_from"),
    date_check("as_of"),
    CheckConstraint("covered_from <= as_of", name="period_is_ordered"),
    Index(None, "source_id", "as_of"),
)

import_file = _table(
    "import_file",
    id_column(),
    _text("source_id", ForeignKey("import_source.id")),
    _text("document_id", ForeignKey("document.id")),
    _text("format"),
    _text("period_from"),
    _text("period_to"),
    _text("exported_on"),
    _integer("opening_amount", nullable=True),
    _integer("closing_amount", nullable=True),
    _integer("new_count"),
    _integer("duplicate_count"),
    _text("imported_at"),
    _text("actor"),
    date_check("period_from"),
    date_check("period_to"),
    date_check("exported_on"),
    CheckConstraint("period_from <= period_to", name="period_is_ordered"),
    UniqueConstraint("document_id"),
    Index(None, "source_id", "period_from"),
)

source_line = _table(
    "source_line",
    id_column(),
    _text("source_id", ForeignKey("import_source.id")),
    _text("line_date"),
    _text("direction"),
    _integer("amount"),
    _integer("balance_amount", nullable=True),
    _text("identity_key"),
    _integer("occurrence_no"),
    _text("kind_code"),
    _text("counterparty_raw", nullable=True),
    _text("counterparty_norm", nullable=True),
    _text("description", nullable=True),
    _text("original_amount", nullable=True),
    _text("original_currency", nullable=True),
    # カードの支払いの承認番号と、端末の番号
    _text("approval_no", nullable=True),
    _text("terminal_id", nullable=True),
    _text("state"),
    _text("superseded_by_id", ForeignKey("source_line.id"), nullable=True),
    _text("excluded_at", nullable=True),
    _text("excluded_reason", nullable=True),
    date_check("line_date"),
    one_of("direction", ("IN", "OUT")),
    one_of("kind_code", ("CASH", "TRANSFER", "DIRECT_DEBIT", "OTHER", "CORRECTION")),
    one_of("state", ("CONFIRMED", "PENDING", "SUPERSEDED")),
    _positive("amount"),
    CheckConstraint(
        "(excluded_at IS NULL) = (excluded_reason IS NULL)", name="exclusion_has_reason"
    ),
    UniqueConstraint("source_id", "identity_key", "occurrence_no"),
    Index(None, "source_id", "line_date"),
    Index(None, "counterparty_norm"),
    Index(None, "approval_no"),
)

source_line_origin = _table(
    "source_line_origin",
    Column("import_file_id", Text, ForeignKey("import_file.id"), primary_key=True, nullable=False),
    Column("row_no", Integer, primary_key=True, autoincrement=False),
    _text("source_line_id", ForeignKey("source_line.id")),
    _text("raw_json"),
    Index(None, "source_line_id"),
)

# 取引

transaction = _table(
    "transaction",
    id_column(),
    _text("merged_into_id", ForeignKey("transaction.id"), nullable=True),
    _text("related_transaction_id", ForeignKey("transaction.id"), nullable=True),
    CheckConstraint("merged_into_id IS NOT id", name="merged_into_other"),
    Index(None, "merged_into_id"),
)

transaction_link = _table(
    "transaction_link",
    id_column(),
    _text("transaction_id", ForeignKey("transaction.id")),
    _text("source_line_id", ForeignKey("source_line.id")),
    _text("linked_at"),
    _text("linked_by"),
    _text("unlinked_at", nullable=True),
    _text("unlinked_by", nullable=True),
    CheckConstraint("(unlinked_at IS NULL) = (unlinked_by IS NULL)", name="unlink_has_actor"),
    Index(None, "transaction_id"),
    Index(
        "uq_transaction_link_active_line",
        "source_line_id",
        unique=True,
        sqlite_where=Column("unlinked_at", Text).is_(None),
    ),
)

# 仕訳

journal_entry = _table(
    "journal_entry",
    id_column(),
    _integer("year", ForeignKey("fiscal_year.year")),
    _integer("entry_no", nullable=True),
    _text("entry_date"),
    _text("kind"),
    _text("description"),
    _text("state"),
    _text("adjustment_type", nullable=True),
    _integer("target_year", nullable=True),
    _text("reverses_entry_id", ForeignKey("journal_entry.id"), nullable=True),
    _text("corrects_entry_id", ForeignKey("journal_entry.id"), nullable=True),
    _text("reason", nullable=True),
    _text("actor"),
    _text("posted_at", nullable=True),
    date_check("entry_date"),
    one_of("kind", ("OPENING", "NORMAL", "ADJUSTMENT", "REVERSAL")),
    one_of("state", ("BUILDING", "POSTED")),
    one_of("adjustment_type", ("DEPRECIATION", "APPORTIONMENT", "CONSUMPTION_TAX")),
    CheckConstraint("adjustment_type IS NULL OR kind = 'ADJUSTMENT'", name="adjustment_has_kind"),
    CheckConstraint(
        "(kind = 'REVERSAL') = (reverses_entry_id IS NOT NULL)", name="reversal_has_target"
    ),
    CheckConstraint(
        "(reverses_entry_id IS NULL AND corrects_entry_id IS NULL) OR reason IS NOT NULL",
        name="change_has_reason",
    ),
    CheckConstraint(
        "(state = 'POSTED') = (entry_no IS NOT NULL) "
        "AND (state = 'POSTED') = (posted_at IS NOT NULL)",
        name="posted_has_number",
    ),
    UniqueConstraint("year", "entry_no"),
    UniqueConstraint("reverses_entry_id"),
    UniqueConstraint("corrects_entry_id"),
    Index(None, "entry_date"),
)

journal_line = _table(
    "journal_line",
    id_column(),
    _text("entry_id", ForeignKey("journal_entry.id")),
    _integer("line_no"),
    _text("side"),
    _text("account_code", ForeignKey("account.code")),
    _integer("amount"),
    _text("partner_id", ForeignKey("partner.id"), nullable=True),
    _text("tax_category_code", ForeignKey("tax_category.code"), nullable=True),
    _text("tax_date", nullable=True),
    _text("tax_rule_set_id", ForeignKey("tax_rule_set.id"), nullable=True),
    _integer("tax_amount", nullable=True),
    _integer("tax_parent_line_no", nullable=True),
    _text("invoice_status", nullable=True),
    _text("simplified_category", nullable=True),
    _text("settles_line_id", ForeignKey("journal_line.id"), nullable=True),
    _text("memo", nullable=True),
    one_of("side", ("DEBIT", "CREDIT")),
    one_of("invoice_status", ("QUALIFIED", "LEDGER_ONLY", "TRANSITIONAL", "NONE")),
    date_check("tax_date"),
    _positive("amount"),
    CheckConstraint("(tax_category_code IS NULL) = (tax_date IS NULL)", name="tax_has_date"),
    CheckConstraint("(tax_rule_set_id IS NULL) = (tax_amount IS NULL)", name="tax_has_amount"),
    UniqueConstraint("entry_id", "line_no"),
    Index(None, "account_code"),
    Index(None, "partner_id"),
    Index(None, "settles_line_id"),
)

transaction_posting = _table(
    "transaction_posting",
    id_column(),
    _text("transaction_id", ForeignKey("transaction.id")),
    _text("journal_entry_id", ForeignKey("journal_entry.id")),
    *_flag("is_entry_created"),
    _text("released_at", nullable=True),
    Index(
        "uq_transaction_posting_active_transaction",
        "transaction_id",
        unique=True,
        sqlite_where=Column("released_at", Text).is_(None),
    ),
    Index(
        "uq_transaction_posting_active_entry",
        "journal_entry_id",
        unique=True,
        sqlite_where=Column("released_at", Text).is_(None),
    ),
)

posting_rule = _table(
    "posting_rule",
    id_column(),
    _text("name"),
    _text("source_id", ForeignKey("import_source.id"), nullable=True),
    _text("direction", nullable=True),
    _text("kind_code", nullable=True),
    _text("counterparty_pattern", nullable=True),
    _integer("min_amount", nullable=True),
    _integer("max_amount", nullable=True),
    _text("account_code", ForeignKey("account.code")),
    _text("partner_id", ForeignKey("partner.id"), nullable=True),
    _text("tax_category_code", ForeignKey("tax_category.code"), nullable=True),
    _text("description", nullable=True),
    *_flag("auto_post"),
    *_flag("is_active"),
    _integer("priority"),
    one_of("direction", ("IN", "OUT")),
    one_of("kind_code", ("CASH", "TRANSFER", "DIRECT_DEBIT", "OTHER", "CORRECTION")),
    _positive("min_amount"),
    _positive("max_amount"),
    CheckConstraint(
        "min_amount IS NULL OR max_amount IS NULL OR min_amount <= max_amount",
        name="amounts_are_ordered",
    ),
)

document_link = _table(
    "document_link",
    id_column(),
    _text("document_id", ForeignKey("document.id")),
    _text("journal_entry_id", ForeignKey("journal_entry.id"), nullable=True),
    _text("linked_at"),
    _text("linked_by"),
    _text("unlinked_at", nullable=True),
    _text("unlinked_by", nullable=True),
    CheckConstraint("(journal_entry_id IS NOT NULL) = 1", name="has_one_target"),
    CheckConstraint("(unlinked_at IS NULL) = (unlinked_by IS NULL)", name="unlink_has_actor"),
    Index(None, "document_id"),
    # 仕訳ごとに、証憑の有無を調べる
    Index(None, "journal_entry_id"),
    Index(
        "uq_document_link_active_entry",
        "document_id",
        "journal_entry_id",
        unique=True,
        sqlite_where=Column("unlinked_at", Text).is_(None),
    ),
)

# 証憑のファイルが無い経費の扱い。変更は audit_log に残す
document_handling = _table(
    "document_handling",
    Column("entry_id", Text, ForeignKey("journal_entry.id"), primary_key=True, nullable=False),
    # 紙で保管しているか、領収書が無いか
    _text("handling"),
    _text("reason", nullable=True),
    _text("decided_at"),
    _text("actor"),
    one_of("handling", ("PAPER", "NONE")),
    CheckConstraint("(handling = 'NONE') = (reason IS NOT NULL)", name="none_has_reason"),
)

# 決算書の内訳

statement_detail = _table(
    "statement_detail",
    id_column(),
    _integer("year", ForeignKey("fiscal_year.year")),
    _text("kind"),
    _text("partner_id", ForeignKey("partner.id"), nullable=True),
    _integer("amount"),
    _integer("expense_amount"),
    _text("detail_json"),
    _text("created_at"),
    _text("actor"),
    one_of("kind", ("WAGE", "RENT", "INTEREST", "PROFESSIONAL_FEE", "BAD_DEBT_ALLOWANCE")),
    CheckConstraint("amount >= 0 AND expense_amount >= 0", name="amounts_are_not_negative"),
    Index(None, "year", "kind"),
    # 貸倒引当金は、年分に 1 行だけ持つ
    Index(
        "uq_statement_detail_allowance",
        "year",
        unique=True,
        sqlite_where=Column("kind", Text) == "BAD_DEBT_ALLOWANCE",
    ),
)

# 決算スナップショット

closing_snapshot = _table(
    "closing_snapshot",
    id_column(),
    _integer("year", ForeignKey("fiscal_year.year")),
    _integer("revision"),
    _text("contract_version"),
    Column("content", LargeBinary, nullable=False),
    _text("content_sha256"),
    _text("created_at"),
    _text("actor"),
    _text("withdrawn_at", nullable=True),
    UniqueConstraint("year", "revision"),
    Index(
        "uq_closing_snapshot_current",
        "year",
        unique=True,
        sqlite_where=Column("withdrawn_at", Text).is_(None),
    ),
)

# 額の大きい経費を、固定資産でないと確かめた記録
asset_review = _table(
    "asset_review",
    id_column(),
    _text("entry_id", ForeignKey("journal_entry.id")),
    _text("reason"),
    _text("reviewed_at"),
    _text("actor"),
    UniqueConstraint("entry_id"),
)

# 締めたときに保存した帳簿
closing_ledger = _table(
    "closing_ledger",
    Column(
        "snapshot_id", Text, ForeignKey("closing_snapshot.id"), primary_key=True, nullable=False
    ),
    Column("name", Text, primary_key=True, nullable=False),
    Column("format", Text, primary_key=True, nullable=False),
    _text("document_id", ForeignKey("document.id")),
    one_of("name", ("journal", "ledger", "receivable-ledger", "fixed-asset-register")),
    one_of("format", ("pdf", "csv")),
)

# 按分

apportionment_rule = _table(
    "apportionment_rule",
    id_column(),
    _text("account_code", ForeignKey("account.code")),
    _text("partner_id", ForeignKey("partner.id"), nullable=True),
    _integer("business_num"),
    _integer("business_den"),
    _text("timing"),
    _text("basis_note"),
    *period_columns(),
    one_of("timing", ("ENTRY", "YEAR_END")),
    CheckConstraint(
        "business_den > 0 AND business_num >= 0 AND business_num <= business_den",
        name="ratio_is_part",
    ),
    Index(None, "account_code"),
)

# 固定資産

fixed_asset = _table(
    "fixed_asset",
    id_column(),
    _text("name"),
    _integer("quantity"),
    _text("account_code", ForeignKey("account.code")),
    _text("asset_class"),
    _text("acquired_on"),
    _text("service_started_on"),
    _integer("acquisition_amount"),
    _text("treatment"),
    _integer("useful_life_years", nullable=True),
    _text("useful_life_note", nullable=True),
    *_flag("is_rental"),
    *_flag("is_short_lived"),
    _text("acquisition_entry_id", ForeignKey("journal_entry.id"), nullable=True),
    # 家事用から転用した資産。取得の仕訳を、登録のときに作る
    *_flag("is_converted"),
    _integer("private_use_reduction_amount"),
    _integer("opening_year", nullable=True),
    _integer("opening_book_amount", nullable=True),
    _integer("opening_revised_cost_amount", nullable=True),
    _text("created_at"),
    _text("actor"),
    _text("voided_at", nullable=True),
    _text("void_reason", nullable=True),
    one_of(
        "asset_class",
        (
            "BUILDING",
            "BUILDING_FIXTURES",
            "STRUCTURE",
            "MACHINERY",
            "VEHICLE",
            "TOOLS",
            "INTANGIBLE",
            "DEFERRED",
        ),
    ),
    one_of(
        "treatment",
        (
            "EXPENSE",
            "LUMP_SUM_3Y",
            "SMALL_ASSET_SPECIAL",
            "STRAIGHT_LINE",
            "DECLINING_BALANCE",
            "DEFERRED_EQUAL",
            "DEFERRED_OPTIONAL",
        ),
    ),
    date_check("acquired_on"),
    date_check("service_started_on"),
    _positive("quantity"),
    _positive("acquisition_amount"),
    CheckConstraint("acquired_on <= service_started_on", name="service_follows_acquisition"),
    CheckConstraint(
        "(opening_year IS NULL) = (opening_book_amount IS NULL)", name="opening_is_complete"
    ),
    CheckConstraint("(voided_at IS NULL) = (void_reason IS NULL)", name="void_has_reason"),
    Index(None, "acquisition_entry_id"),
)

fixed_asset_usage = _table(
    "fixed_asset_usage",
    id_column(),
    _text("asset_id", ForeignKey("fixed_asset.id")),
    _integer("business_num"),
    _integer("business_den"),
    *period_columns(),
    CheckConstraint(
        "business_den > 0 AND business_num >= 0 AND business_num <= business_den",
        name="ratio_is_part",
    ),
    Index(None, "asset_id"),
)

# 開業費の、利用者が決めた年分ごとの償却の額
fixed_asset_optional_amount = _table(
    "fixed_asset_optional_amount",
    Column("asset_id", Text, ForeignKey("fixed_asset.id"), primary_key=True, nullable=False),
    Column("year", Integer, ForeignKey("fiscal_year.year"), primary_key=True, autoincrement=False),
    _integer("amount"),
    CheckConstraint("amount >= 0", name="amount_is_not_negative"),
)

fixed_asset_disposal = _table(
    "fixed_asset_disposal",
    id_column(),
    _text("asset_id", ForeignKey("fixed_asset.id")),
    _text("kind"),
    _text("disposed_on"),
    # 売却の額、廃材の価額、家事に転用したときの時価
    _integer("proceeds_amount"),
    # 除却で受け取った保険金
    _integer("insurance_amount"),
    _integer("expense_amount"),
    _text("created_at"),
    _text("actor"),
    _text("voided_at", nullable=True),
    _text("void_reason", nullable=True),
    one_of("kind", ("RETIRED", "SOLD", "PRIVATE_USE")),
    date_check("disposed_on"),
    CheckConstraint(
        "min(proceeds_amount, insurance_amount, expense_amount) >= 0",
        name="amounts_are_not_negative",
    ),
    CheckConstraint("(voided_at IS NULL) = (void_reason IS NULL)", name="void_has_reason"),
    Index(
        "uq_fixed_asset_disposal_active_asset",
        "asset_id",
        unique=True,
        sqlite_where=Column("voided_at", Text).is_(None),
    ),
)

fixed_asset_disposal_entry = _table(
    "fixed_asset_disposal_entry",
    Column("journal_entry_id", Text, ForeignKey("journal_entry.id"), primary_key=True),
    _text("disposal_id", ForeignKey("fixed_asset_disposal.id")),
    Index(None, "disposal_id"),
)

depreciation = _table(
    "depreciation",
    Column("asset_id", Text, ForeignKey("fixed_asset.id"), primary_key=True, nullable=False),
    Column("year", Integer, ForeignKey("fiscal_year.year"), primary_key=True, autoincrement=False),
    _integer("opening_book_amount"),
    _integer("base_amount"),
    _integer("rate_num", nullable=True),
    _integer("rate_den", nullable=True),
    _text("tax_rule_set_id", ForeignKey("tax_rule_set.id"), nullable=True),
    _integer("revised_cost_amount", nullable=True),
    _integer("guarantee_amount", nullable=True),
    _integer("months"),
    _integer("depreciation_amount"),
    _integer("business_num"),
    _integer("business_den"),
    _integer("expense_amount"),
    _integer("closing_book_amount"),
    # 償却の額が 0 円の年分では空
    _text("journal_entry_id", ForeignKey("journal_entry.id"), nullable=True),
    CheckConstraint(
        "opening_book_amount - depreciation_amount = closing_book_amount", name="book_is_reduced"
    ),
    CheckConstraint(
        "depreciation_amount >= expense_amount AND expense_amount >= 0", name="expense_is_part"
    ),
    CheckConstraint(
        "journal_entry_id IS NOT NULL OR depreciation_amount = 0", name="amount_has_entry"
    ),
    UniqueConstraint("journal_entry_id"),
)

# 売掛金

invoice = _table(
    "invoice",
    id_column(),
    _text("partner_id", ForeignKey("partner.id")),
    _text("invoice_no", nullable=True),
    _text("accrual_date"),
    _integer("total_amount"),
    _integer("withholding_amount"),
    # 帳簿の開始より前の請求では空
    _text("journal_entry_id", ForeignKey("journal_entry.id"), nullable=True),
    _text("created_at"),
    _text("actor"),
    _text("voided_at", nullable=True),
    _text("void_reason", nullable=True),
    date_check("accrual_date"),
    _positive("total_amount"),
    CheckConstraint(
        "withholding_amount >= 0 AND withholding_amount <= total_amount",
        name="withholding_is_part",
    ),
    CheckConstraint("(voided_at IS NULL) = (void_reason IS NULL)", name="void_has_reason"),
    UniqueConstraint("journal_entry_id"),
    Index(
        "uq_invoice_active_number",
        "partner_id",
        "invoice_no",
        unique=True,
        sqlite_where=Column("voided_at", Text).is_(None),
    ),
    Index(None, "accrual_date"),
)

settlement = _table(
    "settlement",
    id_column(),
    _text("transaction_id", ForeignKey("transaction.id"), nullable=True),
    _text("settled_on"),
    _text("journal_entry_id", ForeignKey("journal_entry.id")),
    _text("created_at"),
    _text("actor"),
    _text("voided_at", nullable=True),
    _text("void_reason", nullable=True),
    date_check("settled_on"),
    CheckConstraint("(voided_at IS NULL) = (void_reason IS NULL)", name="void_has_reason"),
    UniqueConstraint("journal_entry_id"),
    Index(None, "transaction_id"),
)

settlement_allocation = _table(
    "settlement_allocation",
    Column("settlement_id", Text, ForeignKey("settlement.id"), primary_key=True, nullable=False),
    Column("invoice_id", Text, ForeignKey("invoice.id"), primary_key=True, nullable=False),
    _integer("cash_amount"),
    _integer("withholding_amount"),
    _integer("fee_amount"),
    _integer("bad_debt_amount"),
    CheckConstraint(
        "min(cash_amount, withholding_amount, fee_amount, bad_debt_amount) >= 0 "
        "AND cash_amount + withholding_amount + fee_amount + bad_debt_amount > 0",
        name="amounts_are_valid",
    ),
    Index(None, "invoice_id"),
)

_ENTRY_OF_NEW = "(SELECT state FROM journal_entry WHERE id = NEW.entry_id) = 'POSTED'"
_ENTRY_OF_OLD = "(SELECT state FROM journal_entry WHERE id = OLD.entry_id) = 'POSTED'"
_POSTING = "NEW.state = 'POSTED' AND OLD.state = 'BUILDING'"
_LINES = "SELECT {} FROM journal_line WHERE entry_id = NEW.id"
_BALANCE = _LINES.format("coalesce(sum(CASE side WHEN 'DEBIT' THEN amount ELSE -amount END), 0)")
_YEAR = "SELECT 1 FROM fiscal_year y WHERE y.year = NEW.year"

_ALLOCATED = (
    "(SELECT coalesce(sum(a.cash_amount + a.withholding_amount + a.fee_amount "
    "+ a.bad_debt_amount), 0) FROM settlement_allocation a JOIN settlement s "
    "ON s.id = a.settlement_id WHERE a.invoice_id = {} AND s.voided_at IS NULL)"
)

_ASSET_BASIS = (
    "account_code",
    "asset_class",
    "acquired_on",
    "service_started_on",
    "acquisition_amount",
    "treatment",
    "useful_life_years",
    "private_use_reduction_amount",
    "opening_year",
    "opening_book_amount",
    "opening_revised_cost_amount",
    "voided_at",
)

TRIGGERS = [
    *platform_triggers(platform),
    *taxrules.TRIGGERS,
    *_overlap("partner_invoice_registration", "partner_id"),
    reject(
        "journal_entry_starts_building",
        "journal_entry",
        "INSERT",
        "entry_must_start_building",
        "NEW.state <> 'BUILDING'",
    ),
    reject(
        "journal_entry_balance",
        "journal_entry",
        "UPDATE",
        "entry_is_unbalanced",
        f"{_POSTING} AND (({_BALANCE}) <> 0 OR ({_LINES.format('count(*)')}) < 2)",
    ),
    reject(
        "journal_entry_date",
        "journal_entry",
        "UPDATE",
        "entry_date_is_out_of_year",
        f"{_POSTING} AND NOT EXISTS ({_YEAR} AND substr(NEW.entry_date, 1, 4) = "
        "CAST(y.year AS TEXT) AND NEW.entry_date >= y.book_start_date)",
    ),
    reject(
        "journal_entry_year_open",
        "journal_entry",
        "UPDATE",
        "year_is_closed",
        f"{_POSTING} AND NOT EXISTS ({_YEAR} AND y.state = 'OPEN')",
    ),
    reject(
        "journal_entry_posted_no_update",
        "journal_entry",
        "UPDATE",
        "posted_entry_is_fixed",
        "OLD.state = 'POSTED'",
    ),
    reject(
        "journal_entry_posted_no_delete",
        "journal_entry",
        "DELETE",
        "posted_entry_is_fixed",
        "OLD.state = 'POSTED'",
    ),
    reject(
        "journal_line_posted_no_insert",
        "journal_line",
        "INSERT",
        "posted_entry_is_fixed",
        _ENTRY_OF_NEW,
    ),
    reject(
        "journal_line_posted_no_update",
        "journal_line",
        "UPDATE",
        "posted_entry_is_fixed",
        f"{_ENTRY_OF_NEW} OR {_ENTRY_OF_OLD}",
    ),
    reject(
        "journal_line_posted_no_delete",
        "journal_line",
        "DELETE",
        "posted_entry_is_fixed",
        _ENTRY_OF_OLD,
    ),
    reject(
        "fiscal_year_setting_closed",
        "fiscal_year_setting",
        "UPDATE",
        "year_is_closed",
        "(SELECT state FROM fiscal_year WHERE year = OLD.year) = 'CLOSED'",
    ),
    fixed_columns(
        "source_line",
        (
            "id",
            "source_id",
            "line_date",
            "direction",
            "amount",
            "balance_amount",
            "identity_key",
            "occurrence_no",
            "kind_code",
        ),
    ),
    reject("source_line_no_delete", "source_line", "DELETE", "source_line_is_not_deletable"),
    # 過去の帳簿の意味が、周りの表の変更で変わらないようにする
    fixed_columns("account", ("code", "category", "system_role")),
    reject("account_no_delete", "account", "DELETE", "account_is_not_deletable"),
    fixed_columns("tax_category", ("code", "side", "treatment", "rate_kind")),
    reject("tax_category_no_delete", "tax_category", "DELETE", "tax_category_is_not_deletable"),
    fixed_columns(
        "import_source",
        ("id", "nature", "ledger_account_code", "parent_source_id"),
    ),
    # 口座番号の無い形式で登録した取込元には、後から 1 回だけ入れられる
    reject(
        "import_source_account_is_fixed",
        "import_source",
        "UPDATE",
        "import_source_is_fixed",
        "OLD.external_account_hash IS NOT NULL "
        "AND NEW.external_account_hash IS NOT OLD.external_account_hash",
    ),
    reject(
        "import_source_start_in_use",
        "import_source",
        "UPDATE",
        "import_source_is_in_use",
        "NEW.booking_started_on > OLD.booking_started_on "
        "AND EXISTS (SELECT 1 FROM import_file f WHERE f.source_id = OLD.id)",
    ),
    reject("import_source_no_delete", "import_source", "DELETE", "import_source_is_not_deletable"),
    *append_only("import_file"),
    *append_only("source_balance_confirmation"),
    *closable(
        "fiscal_year_confirmation",
        ("invalidated_at",),
        ("id", "year", "code", "answer", "confirmed_at", "actor"),
    ),
    *(
        reject(
            f"{table}_{event.lower()}_closed_year",
            table,
            event,
            "year_is_closed",
            f"(SELECT state FROM fiscal_year WHERE year = {row}.year) = 'CLOSED'",
        )
        for table in ("fiscal_year_confirmation", "statement_detail", "inventory_adjustment")
        for event, row in (("INSERT", "NEW"), ("UPDATE", "OLD"), ("DELETE", "OLD"))
        if not (table == "fiscal_year_confirmation" and event == "DELETE")
    ),
    fixed_columns("document_handling", ("entry_id",)),
    *(
        reject(
            f"document_handling_{event.lower()}_closed_year",
            "document_handling",
            event,
            "year_is_closed",
            "(SELECT y.state FROM journal_entry e JOIN fiscal_year y ON y.year = e.year "
            f"WHERE e.id = {row}.entry_id) = 'CLOSED'",
        )
        for event, row in (("INSERT", "NEW"), ("UPDATE", "OLD"), ("DELETE", "OLD"))
    ),
    *closable(
        "closing_snapshot",
        ("withdrawn_at",),
        (
            "id",
            "year",
            "revision",
            "contract_version",
            "content",
            "content_sha256",
            "created_at",
            "actor",
        ),
    ),
    *append_only("closing_ledger"),
    *append_only("asset_review"),
    # 締めた年分には、必ず現在の決算スナップショットがある
    reject(
        "fiscal_year_close_has_snapshot",
        "fiscal_year",
        "UPDATE",
        "closing_snapshot_is_missing",
        "NEW.state = 'CLOSED' AND NOT EXISTS (SELECT 1 FROM closing_snapshot s "
        "WHERE s.year = NEW.year AND s.withdrawn_at IS NULL)",
    ),
    reject(
        "fiscal_year_reopen_withdraws_snapshot",
        "fiscal_year",
        "UPDATE",
        "closing_snapshot_is_current",
        "NEW.state = 'OPEN' AND EXISTS (SELECT 1 FROM closing_snapshot s "
        "WHERE s.year = NEW.year AND s.withdrawn_at IS NULL)",
    ),
    *append_only("source_line_origin"),
    *append_only("fiscal_year_event"),
    fixed_columns("fiscal_year", ("year",)),
    reject("fiscal_year_no_delete", "fiscal_year", "DELETE", "fiscal_year_is_not_deletable"),
    reject(
        "fiscal_year_start_covers_entries",
        "fiscal_year",
        "UPDATE",
        "entry_is_before_book_start",
        "EXISTS (SELECT 1 FROM journal_entry e WHERE e.year = OLD.year "
        "AND e.entry_date < NEW.book_start_date)",
    ),
    fixed_columns("fiscal_year_setting", ("year",)),
    reject(
        "fiscal_year_setting_no_delete",
        "fiscal_year_setting",
        "DELETE",
        "fiscal_year_setting_is_not_deletable",
    ),
    *closable(
        "transaction_posting",
        ("released_at",),
        ("id", "transaction_id", "journal_entry_id", "is_entry_created"),
    ),
    *closable(
        "transaction_link",
        ("unlinked_at",),
        ("id", "transaction_id", "source_line_id", "linked_at", "linked_by"),
    ),
    *closable(
        "document_link",
        ("unlinked_at",),
        ("id", "document_id", "journal_entry_id", "linked_at", "linked_by"),
    ),
    *(
        reject(
            f"apportionment_rule_overlap_{event.lower()}",
            "apportionment_rule",
            event,
            "apportionment_rule_overlap",
            "EXISTS (SELECT 1 FROM apportionment_rule o WHERE o.account_code = NEW.account_code "
            "AND o.partner_id IS NEW.partner_id AND o.id <> NEW.id "
            "AND o.valid_from <= NEW.valid_to AND NEW.valid_from <= o.valid_to)",
        )
        for event in ("INSERT", "UPDATE")
    ),
    *_overlap("fixed_asset_usage", "asset_id"),
    # 締めた年分で償却を計上した資産の、計算に使う値は変えられない
    reject(
        "fixed_asset_depreciated_is_fixed",
        "fixed_asset",
        "UPDATE",
        "asset_is_depreciated",
        "("
        + " OR ".join(f"NEW.{c} IS NOT OLD.{c}" for c in _ASSET_BASIS)
        + ") AND EXISTS (SELECT 1 FROM depreciation d JOIN fiscal_year y ON y.year = d.year "
        "WHERE d.asset_id = OLD.id AND y.state = 'CLOSED')",
    ),
    *closable("fixed_asset", ("voided_at",), ("id", "created_at", "actor")),
    *closable(
        "fixed_asset_disposal",
        ("voided_at",),
        (
            "id",
            "asset_id",
            "kind",
            "disposed_on",
            "proceeds_amount",
            "insurance_amount",
            "expense_amount",
            "created_at",
            "actor",
        ),
    ),
    *append_only("fixed_asset_disposal_entry"),
    *(
        reject(
            f"{table}_{event.lower()}_closed_year",
            table,
            event,
            "year_is_closed",
            f"(SELECT state FROM fiscal_year WHERE year = {row}.year) = 'CLOSED'",
        )
        for table in ("depreciation", "fixed_asset_optional_amount")
        for event, row in (("INSERT", "NEW"), ("UPDATE", "OLD"), ("DELETE", "OLD"))
    ),
    # 割り当てのある請求の、金額と発生日は変えられない
    reject(
        "invoice_allocated_is_fixed",
        "invoice",
        "UPDATE",
        "invoice_has_settlements",
        "(NEW.partner_id IS NOT OLD.partner_id OR NEW.accrual_date IS NOT OLD.accrual_date "
        "OR NEW.total_amount IS NOT OLD.total_amount "
        "OR (NEW.voided_at IS NOT NULL AND OLD.voided_at IS NULL)) "
        f"AND {_ALLOCATED.format('OLD.id')} > 0",
    ),
    *closable("invoice", ("voided_at",), ("id", "created_at", "actor")),
    *closable(
        "settlement",
        ("voided_at",),
        ("id", "transaction_id", "settled_on", "journal_entry_id", "created_at", "actor"),
    ),
    reject(
        "settlement_allocation_within_balance",
        "settlement_allocation",
        "INSERT",
        "invoice_is_over_allocated",
        "NOT EXISTS (SELECT 1 FROM invoice i WHERE i.id = NEW.invoice_id AND i.voided_at IS NULL "
        f"AND {_ALLOCATED.format('i.id')} + NEW.cash_amount + NEW.withholding_amount "
        "+ NEW.fee_amount + NEW.bad_debt_amount <= i.total_amount)",
    ),
    *append_only("settlement_allocation"),
    reject("transaction_no_delete", '"transaction"', "DELETE", "transaction_is_not_deletable"),
    # 同じ口座の 2 件は、必ず別のお金の動きである
    reject(
        "transaction_link_one_line_per_ledger",
        "transaction_link",
        "INSERT",
        "transaction_has_line_of_source",
        "EXISTS (SELECT 1 FROM transaction_link l JOIN source_line a ON a.id = l.source_line_id "
        "JOIN source_line b ON b.id = NEW.source_line_id "
        "JOIN import_source s ON s.id = a.source_id "
        "WHERE l.transaction_id = NEW.transaction_id AND l.unlinked_at IS NULL "
        # + は、口座の明細をすべて調べる索引を選ばせないため
        "AND s.nature = 'LEDGER' AND +a.source_id = b.source_id)",
    ),
    *(
        sql
        for table in (
            account,
            tax_category,
            fiscal_year,
            fiscal_year_event,
            fiscal_year_setting,
            import_source,
            import_file,
            source_line,
            source_line_origin,
            transaction,
            transaction_link,
            transaction_posting,
            journal_entry,
            journal_line,
            document_link,
            document_handling,
            fiscal_year_confirmation,
            source_balance_confirmation,
            statement_detail,
            inventory_adjustment,
            closing_snapshot,
            closing_ledger,
            asset_review,
            apportionment_rule,
            fixed_asset,
            fixed_asset_usage,
            fixed_asset_disposal,
            fixed_asset_disposal_entry,
            depreciation,
            invoice,
            settlement,
            settlement_allocation,
        )
        for sql in reject_replace(table)
    ),
]

VIEWS = [
    # base_kind は、反対仕訳では打ち消した仕訳の種類。期首残高と決算の仕訳を見分ける
    "CREATE VIEW posted_line AS SELECT l.*, e.year, e.entry_no, e.entry_date, e.kind, "
    "coalesce(o.kind, e.kind) AS base_kind, e.description, e.posted_at, e.reverses_entry_id, "
    "CASE l.side WHEN 'DEBIT' THEN l.amount ELSE -l.amount END AS signed_amount, "
    # 税抜経理で分けた消費税の行を足した、税込の額
    "l.amount + coalesce(t.amount, 0) AS gross_amount "
    "FROM journal_line l JOIN journal_entry e ON e.id = l.entry_id "
    "LEFT JOIN journal_line t ON t.entry_id = l.entry_id AND t.tax_parent_line_no = l.line_no "
    "LEFT JOIN journal_entry o ON o.id = e.reverses_entry_id WHERE e.state = 'POSTED'",
]

# 登録した仕訳の行。上のビューを、問い合わせで使うための定義
posted_line = table(
    "posted_line",
    *(column(c.name, c.type) for c in journal_line.columns),
    column("year", Integer),
    column("entry_no", Integer),
    column("entry_date", Text),
    column("kind", Text),
    column("base_kind", Text),
    column("description", Text),
    column("posted_at", Text),
    column("reverses_entry_id", Text),
    column("signed_amount", Integer),
    column("gross_amount", Integer),
)
