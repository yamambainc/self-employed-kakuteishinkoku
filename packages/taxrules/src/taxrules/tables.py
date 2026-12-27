"""テーブルの定義と、適用期間の重なりを拒否するトリガー。"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    Integer,
    MetaData,
    PrimaryKeyConstraint,
    Table,
    Text,
    UniqueConstraint,
)

from taxrules.basis import BASES


@dataclass(frozen=True)
class RuleTables:
    rule: Table
    rule_set: Table
    rule_row: Table


def _date_check(column: str) -> CheckConstraint:
    return CheckConstraint(f"{column} IS date({column})", name=f"ck_tax_rule_set_{column}")


def define_tables(metadata: MetaData) -> RuleTables:
    """テーブルを metadata に足して返す。トリガーは TRIGGERS を別に実行する。"""
    bases = ", ".join(f"'{name}'" for name in BASES)
    rule = Table(
        "tax_rule",
        metadata,
        Column("code", Text, primary_key=True),
        Column("name", Text, nullable=False),
        Column("date_basis", Text, nullable=False),
        Column("rounding", Text),
        Column("rounding_unit", Integer),
        CheckConstraint(f"date_basis IN ({bases})", name="ck_tax_rule_date_basis"),
        CheckConstraint(
            "rounding IN ('FLOOR', 'CEIL', 'HALF_UP')",
            name="ck_tax_rule_rounding",
        ),
        CheckConstraint(
            "(rounding IS NULL) = (rounding_unit IS NULL) AND rounding_unit > 0",
            name="ck_tax_rule_rounding_unit",
        ),
        sqlite_strict=True,
    )
    rule_set = Table(
        "tax_rule_set",
        metadata,
        Column("id", Text, primary_key=True),
        Column("rule_code", Text, ForeignKey("tax_rule.code"), nullable=False),
        Column("valid_from", Text, nullable=False),
        Column("valid_to", Text, nullable=False),
        Column("source_title", Text, nullable=False),
        Column("source_url", Text, nullable=False),
        _date_check("valid_from"),
        _date_check("valid_to"),
        CheckConstraint("valid_from <= valid_to", name="ck_tax_rule_set_period"),
        UniqueConstraint("rule_code", "valid_from", name="uq_tax_rule_set_start"),
        sqlite_strict=True,
    )
    rule_row = Table(
        "tax_rule_row",
        metadata,
        Column("set_id", Text, ForeignKey("tax_rule_set.id", ondelete="CASCADE"), nullable=False),
        Column("key1", Text, nullable=False),
        Column("key2", Text, nullable=False),
        Column("lower_amount", Integer, nullable=False),
        Column("upper_amount", Integer),
        Column("amount", Integer),
        Column("pre_divisor", Integer),
        Column("pre_unit", Integer),
        Column("rate_num", Integer),
        Column("rate_den", Integer),
        Column("offset_amount", Integer),
        PrimaryKeyConstraint("set_id", "key1", "key2", "lower_amount"),
        CheckConstraint("upper_amount > lower_amount", name="ck_tax_rule_row_band"),
        CheckConstraint(
            "(rate_num IS NULL) = (rate_den IS NULL) AND rate_num >= 0 AND rate_den > 0",
            name="ck_tax_rule_row_rate",
        ),
        sqlite_strict=True,
    )
    return RuleTables(rule, rule_set, rule_row)


_OVERLAP = """
CREATE TRIGGER tax_rule_set_no_overlap_{event}
BEFORE {timing} ON tax_rule_set
WHEN EXISTS (
  SELECT 1 FROM tax_rule_set
  WHERE rule_code = NEW.rule_code
    AND {other}
    AND valid_from <= NEW.valid_to
    AND NEW.valid_from <= valid_to
)
BEGIN
  SELECT RAISE(ABORT, 'tax_rule_set: overlapping period');
END
""".strip()

TRIGGERS = (
    _OVERLAP.format(event="insert", timing="INSERT", other="id <> NEW.id"),
    _OVERLAP.format(event="update", timing="UPDATE", other="id <> OLD.id"),
)
"""マイグレーションで、テーブルを作った後に実行する SQL。"""
