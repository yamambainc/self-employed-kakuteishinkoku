"""どのサービスのデータベースにも作るテーブル。"""

from dataclasses import dataclass

from sqlalchemy import CheckConstraint, Column, ForeignKey, Index, Integer, MetaData, Table, Text

from service_platform.columns import (
    append_only,
    closable,
    date_check,
    fixed_columns,
    id_column,
    one_of,
    reject,
    reject_replace,
)

DOCUMENT_KINDS = (
    "RECEIPT",
    "INVOICE_ISSUED",
    "INVOICE_RECEIVED",
    "IMPORT_FILE",
    "CERTIFICATE",
    "GENERATED",
    "OTHER",
)
# 電子取引のデータの保存で、取引日、金額、取引先の検索が要る種類
SEARCHABLE_KINDS = ("RECEIPT", "INVOICE_ISSUED", "INVOICE_RECEIVED")
RECEIVED_AS = ("ELECTRONIC", "PAPER_COPY")

NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s",
    "pk": "pk_%(table_name)s",
}


@dataclass(frozen=True)
class PlatformTables:
    audit_log: Table
    idempotency_key: Table
    document: Table
    document_file_loss: Table


def define_tables(metadata: MetaData, *, counterparty: str | None = None) -> PlatformTables:
    """共通のテーブルを metadata に足す。

    counterparty は証憑の取引先が指す列。取引先のテーブルを持たないサービスでは省く。
    """
    audit_log = Table(
        "audit_log",
        metadata,
        id_column(),
        Column("table_name", Text, nullable=False),
        Column("row_id", Text, nullable=False),
        Column("action", Text, nullable=False),
        Column("before_json", Text),
        Column("after_json", Text),
        Column("actor", Text, nullable=False),
        Column("occurred_at", Text, nullable=False),
        one_of("action", ("CREATE", "UPDATE", "VOID")),
        Index(None, "table_name", "row_id"),
        sqlite_strict=True,
    )
    idempotency_key = Table(
        "idempotency_key",
        metadata,
        Column("key", Text, primary_key=True, nullable=False),
        Column("fingerprint", Text, nullable=False),
        Column("status", Integer, nullable=False),
        Column("response_json", Text, nullable=False),
        Column("created_at", Text, nullable=False),
        sqlite_strict=True,
    )
    searchable = ", ".join(f"'{k}'" for k in SEARCHABLE_KINDS)
    document = Table(
        "document",
        metadata,
        id_column(),
        Column("kind", Text, nullable=False),
        Column("received_as", Text, nullable=False),
        Column("object_key", Text, nullable=False),
        Column("sha256", Text, nullable=False),
        Column("file_name", Text, nullable=False),
        Column("media_type", Text, nullable=False),
        Column("byte_size", Integer, nullable=False),
        Column("transaction_date", Text),
        Column("amount", Integer),
        Column("counterparty", Text, *([ForeignKey(counterparty)] if counterparty else [])),
        Column("created_at", Text, nullable=False),
        Column("actor", Text, nullable=False),
        Column("voided_at", Text),
        Column("void_reason", Text),
        one_of("kind", DOCUMENT_KINDS),
        one_of("received_as", RECEIVED_AS),
        date_check("transaction_date"),
        CheckConstraint("amount IS NULL OR amount >= 0", name="amount_is_not_negative"),
        CheckConstraint("byte_size > 0", name="has_content"),
        CheckConstraint("length(sha256) = 64", name="sha256_length"),
        CheckConstraint(
            f"kind NOT IN ({searchable}) OR (transaction_date IS NOT NULL "
            "AND amount IS NOT NULL AND counterparty IS NOT NULL)",
            name="is_searchable",
        ),
        CheckConstraint("(voided_at IS NULL) = (void_reason IS NULL)", name="void_has_reason"),
        Index(None, "transaction_date"),
        Index(None, "counterparty"),
        Index(
            "uq_document_import_file",
            "sha256",
            unique=True,
            sqlite_where=Column("kind", Text) == "IMPORT_FILE",
        ),
        sqlite_strict=True,
    )
    document_file_loss = Table(
        "document_file_loss",
        metadata,
        id_column(),
        Column("document_id", Text, ForeignKey("document.id"), nullable=False),
        Column("confirmed_at", Text, nullable=False),
        Column("actor", Text, nullable=False),
        Column("found_at", Text),
        Index(
            "uq_document_file_loss_active",
            "document_id",
            unique=True,
            sqlite_where=Column("found_at", Text).is_(None),
        ),
        sqlite_strict=True,
    )
    return PlatformTables(audit_log, idempotency_key, document, document_file_loss)


FILE_COLUMNS = (
    "id",
    "object_key",
    "sha256",
    "file_name",
    "media_type",
    "byte_size",
    "kind",
    "received_as",
    "created_at",
    "actor",
)


def triggers(tables: PlatformTables) -> list[str]:
    return [
        *append_only("audit_log"),
        *reject_replace(tables.audit_log),
        *reject_replace(tables.document),
        reject("document_no_delete", "document", "DELETE", "document_is_not_deletable"),
        fixed_columns("document", FILE_COLUMNS),
        reject(
            "document_void_is_final",
            "document",
            "UPDATE",
            "document_is_voided",
            "OLD.voided_at IS NOT NULL",
        ),
        *reject_replace(tables.document_file_loss),
        *closable(
            "document_file_loss",
            ("found_at",),
            ("id", "document_id", "confirmed_at", "actor"),
        ),
    ]
