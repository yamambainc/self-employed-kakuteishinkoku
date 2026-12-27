"""申告サービスのテーブルの定義。

列の意味は docs/design/filing/data-model に書く。
"""

import taxrules
from service_platform.columns import (
    append_only,
    closable,
    fixed_columns,
    id_column,
    one_of,
    reject,
    reject_replace,
)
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
)
from sqlalchemy.schema import SchemaItem

metadata = MetaData(naming_convention=NAMING)
_tax_rules = taxrules.define_tables(metadata)

INCOME_KINDS = (
    "REAL_ESTATE",
    "INTEREST",
    "DIVIDEND",
    "SALARY",
    "PUBLIC_PENSION",
    "MISC_BUSINESS",
    "MISC_OTHER",
    "TRANSFER",
    "OCCASIONAL",
    "GENERAL_STOCK",
    "LISTED_STOCK",
    "LISTED_DIVIDEND",
    "FUTURES",
)
INPUT_TYPES = (
    "TAXPAYER",
    "BUSINESS",
    "OTHER_INCOME",
    "DEDUCTION",
    "FAMILY",
    "PREPAYMENT",
    "UNPAID_WITHHOLDING",
)
# 年分に 1 行だけの種類
SINGLE_TYPES = ("TAXPAYER", "BUSINESS", "PREPAYMENT")
LOSS_KINDS = (
    "NET_LOSS",
    "VARIABLE_INCOME",
    "DISASTER_ASSET",
    "CASUALTY_LOSS",
    "LISTED_STOCK",
    "FUTURES",
)


def _table(name: str, *items: SchemaItem) -> Table:
    return Table(name, metadata, *items, sqlite_strict=True)


def _text(name: str, *items: SchemaItem, nullable: bool = False) -> Column[str]:
    return Column(name, Text, *items, nullable=nullable)


def _integer(name: str, *items: SchemaItem, nullable: bool = False) -> Column[int]:
    return Column(name, Integer, *items, nullable=nullable)


def _year(*, primary_key: bool = False) -> Column[int]:
    return Column(
        "year",
        Integer,
        ForeignKey("filing_year.year"),
        primary_key=primary_key,
        autoincrement=False,
        nullable=False,
    )


# 年分

filing_year = _table(
    "filing_year",
    Column("year", Integer, primary_key=True, autoincrement=False),
    _text("state"),
    # 参照が輪になるので、外部キーを張らず、トリガーで確かめる
    _text("active_import_id", nullable=True),
    one_of("state", ("OPEN", "FINALIZED")),
)

filing_year_setting = _table(
    "filing_year_setting",
    _year(primary_key=True),
    _text("electronic_books"),
    one_of("electronic_books", ("NONE", "SUPERIOR", "SEAMLESS")),
)

filing_year_income_kind = _table(
    "filing_year_income_kind",
    _year(primary_key=True),
    Column("kind", Text, primary_key=True, nullable=False),
    one_of("kind", INCOME_KINDS),
)

filing_year_confirmation = _table(
    "filing_year_confirmation",
    id_column(),
    _year(),
    _text("code"),
    _text("answer"),
    _text("confirmed_at"),
    _text("actor"),
    _text("invalidated_at", nullable=True),
    one_of(
        "code",
        (
            "COPIED_SETTINGS",
            "UNSUPPORTED_INCOME",
            "UNSUPPORTED_TAX_CREDIT",
            "UNSUPPORTED_DEDUCTION",
            "UNSUPPORTED_LOSS",
            "ELECTRONIC_BOOKS_KEPT",
            "ELECTRONIC_BOOKS_NOTICE",
            "UNPAID_WITHHOLDING",
        ),
    ),
    one_of("answer", ("YES", "NO", "NONE", "EXISTS")),
    CheckConstraint(
        "(code LIKE 'UNSUPPORTED%') = (answer IN ('NONE', 'EXISTS'))", name="answer_fits_code"
    ),
    Index(
        "uq_filing_year_confirmation_active",
        "year",
        "code",
        unique=True,
        sqlite_where=Column("invalidated_at", Text).is_(None),
    ),
)

# 取り込んだ決算

closing_import = _table(
    "closing_import",
    id_column(),
    _year(),
    _text("kind"),
    # 決算サービスの版。別のデータベースなので、外部キーは張れない
    _text("snapshot_id", nullable=True),
    _integer("revision", nullable=True),
    _text("snapshot_created_at", nullable=True),
    _text("contract_version"),
    Column("content", LargeBinary, nullable=False),
    _text("content_sha256"),
    _text("trial_notes_json", nullable=True),
    _text("imported_at"),
    _text("actor"),
    one_of("kind", ("FINAL", "TRIAL")),
    CheckConstraint(
        "(kind = 'FINAL') = (snapshot_id IS NOT NULL) "
        "AND (snapshot_id IS NULL) = (revision IS NULL) "
        "AND (kind = 'TRIAL') = (trial_notes_json IS NOT NULL)",
        name="kind_fits_version",
    ),
    Index(None, "year"),
)

# 申告情報

filing_input = _table(
    "filing_input",
    id_column(),
    _year(),
    _text("type"),
    _text("content_json"),
    _text("created_at"),
    _text("actor"),
    one_of("type", INPUT_TYPES),
    Index(None, "year", "type"),
    Index(
        "uq_filing_input_single",
        "year",
        "type",
        unique=True,
        sqlite_where=Column("type", Text).in_(SINGLE_TYPES),
    ),
)

# 計算の記録

calculation_run = _table(
    "calculation_run",
    id_column(),
    _year(),
    _text("closing_import_id", ForeignKey("closing_import.id")),
    _text("input_hash"),
    _text("input_json"),
    _text("result_json"),
    _text("created_at"),
    _text("actor"),
    Index(None, "year"),
)

filing_year_event = _table(
    "filing_year_event",
    id_column(),
    _year(),
    _text("kind"),
    _text("reason", nullable=True),
    _text("closing_import_id", ForeignKey("closing_import.id")),
    _text("calculation_run_id", ForeignKey("calculation_run.id")),
    _text("actor"),
    _text("occurred_at"),
    one_of("kind", ("FINALIZE", "UNFINALIZE")),
    CheckConstraint("kind = 'FINALIZE' OR reason IS NOT NULL", name="unfinalize_has_reason"),
    Index(None, "year"),
)

# 繰越損失

loss_carryover = _table(
    "loss_carryover",
    id_column(),
    _integer("origin_year"),
    _text("kind"),
    _text("origin_return_type"),
    _integer("amount"),
    _text("source"),
    _text("calculation_run_id", ForeignKey("calculation_run.id"), nullable=True),
    _text("created_at"),
    _text("actor"),
    _text("voided_at", nullable=True),
    one_of("kind", LOSS_KINDS),
    one_of("origin_return_type", ("BLUE", "WHITE")),
    one_of("source", ("CALCULATED", "ENTERED")),
    CheckConstraint("amount > 0", name="amount_is_positive"),
    CheckConstraint(
        "(source = 'CALCULATED') = (calculation_run_id IS NOT NULL)", name="source_has_run"
    ),
    Index(
        "uq_loss_carryover_active",
        "origin_year",
        "kind",
        unique=True,
        sqlite_where=Column("voided_at", Text).is_(None),
    ),
)

loss_carryover_usage = _table(
    "loss_carryover_usage",
    id_column(),
    _text("loss_carryover_id", ForeignKey("loss_carryover.id")),
    _integer("used_year", ForeignKey("filing_year.year")),
    _integer("amount"),
    _text("calculation_run_id", ForeignKey("calculation_run.id")),
    _text("voided_at", nullable=True),
    CheckConstraint("amount > 0", name="amount_is_positive"),
    Index(
        "uq_loss_carryover_usage_active",
        "loss_carryover_id",
        "used_year",
        unique=True,
        sqlite_where=Column("voided_at", Text).is_(None),
    ),
)

# 証憑と書類

platform = define_tables(metadata)
audit_log = platform.audit_log
idempotency_key = platform.idempotency_key
document = platform.document

document_link = _table(
    "document_link",
    id_column(),
    _text("document_id", ForeignKey("document.id")),
    # 消した申告情報との結び付けも、履歴として残す
    _text("filing_input_id", nullable=True),
    _text("loss_carryover_id", ForeignKey("loss_carryover.id"), nullable=True),
    _text("linked_at"),
    _text("linked_by"),
    _text("unlinked_at", nullable=True),
    _text("unlinked_by", nullable=True),
    CheckConstraint(
        "(filing_input_id IS NOT NULL) + (loss_carryover_id IS NOT NULL) = 1",
        name="has_one_target",
    ),
    CheckConstraint("(unlinked_at IS NULL) = (unlinked_by IS NULL)", name="unlink_has_actor"),
    Index(None, "document_id"),
    Index(None, "filing_input_id"),
    Index(None, "loss_carryover_id"),
)

generated_report = _table(
    "generated_report",
    id_column(),
    _year(),
    _text("document_id", ForeignKey("document.id")),
    _text("report"),
    _text("format"),
    _text("closing_import_id", ForeignKey("closing_import.id")),
    # 申告の確定の前に作った、消費税のデータでは空
    _text("calculation_run_id", ForeignKey("calculation_run.id"), nullable=True),
    # 控えでは空
    _text("procedure_version", nullable=True),
    _text("created_at"),
    one_of("format", ("PDF", "XTX")),
    UniqueConstraint("document_id"),
    Index(None, "year"),
)

_FINALIZED = "(SELECT state FROM filing_year WHERE year = {}.year) = 'FINALIZED'"
_USED = (
    "(SELECT coalesce(sum(u.amount), 0) FROM loss_carryover_usage u "
    "WHERE u.loss_carryover_id = {} AND u.voided_at IS NULL)"
)

TRIGGERS = [
    *platform_triggers(platform),
    *taxrules.TRIGGERS,
    # 確定した年分の、設定と申告情報は変えられない
    *(
        reject(
            f"{table}_{event.lower()}_finalized",
            table,
            event,
            "filing_is_finalized",
            " OR ".join(_FINALIZED.format(row) for row in rows),
        )
        for table in (
            "filing_year_setting",
            "filing_year_income_kind",
            "filing_year_confirmation",
            "filing_input",
        )
        for event, rows in (("INSERT", ("NEW",)), ("UPDATE", ("OLD", "NEW")), ("DELETE", ("OLD",)))
    ),
    fixed_columns("filing_year", ("year",)),
    reject("filing_year_no_delete", "filing_year", "DELETE", "filing_year_is_not_deletable"),
    reject(
        "filing_year_import_exists",
        "filing_year",
        "UPDATE",
        "closing_import_is_missing",
        "NEW.active_import_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM closing_import i "
        "WHERE i.id = NEW.active_import_id AND i.year = NEW.year)",
    ),
    # 確定した決算を取り込んでいない年分は、確定できない
    reject(
        "filing_year_finalize_needs_final",
        "filing_year",
        "UPDATE",
        "closing_is_not_final",
        "NEW.state = 'FINALIZED' AND NOT EXISTS (SELECT 1 FROM closing_import i "
        "WHERE i.id = NEW.active_import_id AND i.kind = 'FINAL')",
    ),
    reject(
        "filing_year_finalized_import",
        "filing_year",
        "UPDATE",
        "filing_is_finalized",
        "OLD.state = 'FINALIZED' AND NEW.state = 'FINALIZED' "
        "AND NEW.active_import_id IS NOT OLD.active_import_id",
    ),
    *append_only("closing_import"),
    *append_only("calculation_run"),
    reject(
        "calculation_run_needs_final",
        "calculation_run",
        "INSERT",
        "closing_is_not_final",
        "(SELECT kind FROM closing_import WHERE id = NEW.closing_import_id) <> 'FINAL'",
    ),
    *append_only("filing_year_event"),
    *append_only("generated_report"),
    *closable(
        "filing_year_confirmation",
        ("invalidated_at",),
        ("id", "year", "code", "answer", "confirmed_at", "actor"),
    ),
    *closable(
        "loss_carryover",
        ("voided_at",),
        (
            "id",
            "origin_year",
            "kind",
            "origin_return_type",
            "amount",
            "source",
            "calculation_run_id",
            "created_at",
            "actor",
        ),
    ),
    *closable(
        "loss_carryover_usage",
        ("voided_at",),
        ("id", "loss_carryover_id", "used_year", "amount", "calculation_run_id"),
    ),
    reject(
        "loss_carryover_usage_within_amount",
        "loss_carryover_usage",
        "INSERT",
        "loss_is_used_up",
        "NOT EXISTS (SELECT 1 FROM loss_carryover l WHERE l.id = NEW.loss_carryover_id "
        f"AND l.voided_at IS NULL AND {_USED.format('l.id')} + NEW.amount <= l.amount)",
    ),
    reject(
        "loss_carryover_used_is_kept",
        "loss_carryover",
        "UPDATE",
        "loss_is_used",
        f"NEW.voided_at IS NOT NULL AND {_USED.format('OLD.id')} > 0",
    ),
    *closable(
        "document_link",
        ("unlinked_at",),
        ("id", "document_id", "filing_input_id", "loss_carryover_id", "linked_at", "linked_by"),
    ),
    *(
        sql
        for table in (
            filing_year,
            filing_year_setting,
            filing_year_income_kind,
            filing_year_confirmation,
            filing_year_event,
            closing_import,
            filing_input,
            calculation_run,
            loss_carryover,
            loss_carryover_usage,
            document_link,
            generated_report,
        )
        for sql in reject_replace(table)
    ),
]

VIEWS: list[str] = []
