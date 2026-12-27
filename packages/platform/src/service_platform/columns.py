"""どのサービスのテーブルも使う、列と制約の作り方。"""

from collections.abc import Iterable

from sqlalchemy import CheckConstraint, Column, Table, Text, UniqueConstraint
from sqlalchemy.dialects.sqlite import dialect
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


def fixed_columns(table: str, columns: Iterable[str]) -> str:
    """列の変更を拒否するトリガーの SQL。"""
    changed = " OR ".join(f"NEW.{c} IS NOT OLD.{c}" for c in columns)
    return reject(f"{table}_fixed_columns", table, "UPDATE", f"{table}_is_fixed", changed)


def append_only(table: str) -> list[str]:
    """行の変更と削除を拒否するトリガーの SQL。"""
    return [
        reject(f"{table}_no_{event.lower()}", table, event, f"{table}_is_append_only")
        for event in ("UPDATE", "DELETE")
    ]


def closable(table: str, closing: Iterable[str], columns: Iterable[str]) -> list[str]:
    """終わりの日時を 1 回だけ入れられる行の、ほかの変更と削除を拒否するトリガーの SQL。"""
    first, *_ = closing
    return [
        reject(f"{table}_no_delete", table, "DELETE", f"{table}_is_not_deletable"),
        fixed_columns(table, columns),
        reject(
            f"{table}_closed", table, "UPDATE", f"{table}_is_closed", f"OLD.{first} IS NOT NULL"
        ),
    ]


def reject_replace(table: Table) -> list[str]:
    """INSERT OR REPLACE と UPDATE OR REPLACE で、ある行を消す書き込みを拒否するトリガーの SQL。

    REPLACE による削除では、既定では DELETE のトリガーが動かない。
    """
    name = f'"{table.name}"' if table.name == "transaction" else table.name
    keys: list[tuple[list[str], str]] = [([c.name for c in table.primary_key], "")]
    keys += sorted(
        ([c.name for c in u.columns], "")
        for u in table.constraints
        if isinstance(u, UniqueConstraint)
    )
    for index in sorted(table.indexes, key=lambda i: str(i.name)):
        if index.unique:
            where = index.dialect_options["sqlite"]["where"]
            sql = where.compile(dialect=dialect(), compile_kwargs={"literal_binds": True})
            keys.append(([c.name for c in index.columns], str(sql)))
    same = " OR ".join(
        "(" + " AND ".join([*(f"o.{c} = NEW.{c}" for c in columns), *_partial(where)]) + ")"
        for columns, where in keys
    )
    found = f"EXISTS (SELECT 1 FROM {name} o WHERE {{}}({same}))"
    message = f"{table.name}_already_exists"
    return [
        # rowid だけを合わせた書き込みでも、その行が消える
        reject(
            f"{table.name}_no_replace_insert",
            name,
            "INSERT",
            message,
            found.format("o.rowid = NEW.rowid OR "),
        ),
        reject(
            f"{table.name}_no_replace_update",
            name,
            "UPDATE",
            message,
            found.format("o.rowid <> OLD.rowid AND "),
        ),
    ]


def _partial(where: str) -> list[str]:
    """部分索引の条件を、今の行と新しい行の両方に付ける。"""
    return [f"o.{where}", f"NEW.{where}"] if where else []
