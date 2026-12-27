"""どのサービスのテーブルも使う、列と制約の作り方。"""

from sqlalchemy import CheckConstraint, Column, Text
from sqlalchemy.schema import SchemaItem

# 適用期間の終わりが決まっていないときの値
OPEN_END = "9999-12-31"


def id_column() -> Column[str]:
    return Column("id", Text, primary_key=True, nullable=False)


def date_check(column: str) -> CheckConstraint:
    """実在する日付だけを許す。空の値は NOT NULL の有無に任せる。"""
    return CheckConstraint(
        f"{column} IS NULL OR date({column}) IS {column}", name=f"{column}_is_date"
    )


def one_of(column: str, values: tuple[str, ...]) -> CheckConstraint:
    listed = ", ".join(f"'{v}'" for v in values)
    return CheckConstraint(f"{column} IN ({listed})", name=f"{column}_is_known")


def period_columns() -> tuple[SchemaItem, ...]:
    """両端の日を含む適用期間の列。"""
    return (
        Column("valid_from", Text, nullable=False),
        Column("valid_to", Text, nullable=False, server_default=OPEN_END),
        date_check("valid_from"),
        date_check("valid_to"),
        CheckConstraint("valid_from <= valid_to", name="period_is_ordered"),
    )


def reject(name: str, table: str, event: str, message: str, when: str | None = None) -> str:
    """条件に当たる書き込みを拒否するトリガーの SQL。"""
    condition = f"WHEN {when} " if when else ""
    return (
        f"CREATE TRIGGER {name} BEFORE {event} ON {table} FOR EACH ROW {condition}"
        f"BEGIN SELECT RAISE(ABORT, '{message}'); END"
    )


def reject_overlap(table: str, key: str) -> list[str]:
    """同じ key の行の適用期間が重なる書き込みを拒否するトリガーの SQL。"""
    overlap = (
        f"EXISTS (SELECT 1 FROM {table} o WHERE o.{key} = NEW.{key} AND o.id <> NEW.id "
        "AND o.valid_from <= NEW.valid_to AND NEW.valid_from <= o.valid_to)"
    )
    return [
        reject(f"{table}_overlap_{event.lower()}", table, event, f"{table}_overlap", overlap)
        for event in ("INSERT", "UPDATE")
    ]
