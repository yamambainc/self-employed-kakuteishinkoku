"""リポジトリの YAML を読む。書き方の誤りは、すべて RuleDefinitionError にする。"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date
from importlib.resources import files
from typing import Any

import yaml
from arithmetic import Ratio, Rounding

from taxrules.codes import RULES, RuleCode
from taxrules.model import NO_END, Rule, RuleDefinitionError, RuleRow, RuleSet


class _Loader(yaml.SafeLoader):
    """同じ名前の項目が 2 つあれば拒否する。PyYAML は、黙って後の値を使うため。"""


def _unique_mapping(loader: _Loader, node: yaml.MappingNode) -> dict[Any, Any]:
    keys = [loader.construct_object(key) for key, _ in node.value]
    if len(keys) != len(set(keys)):
        raise RuleDefinitionError(f"同じ項目が 2 つある: {node.start_mark}")
    return loader.construct_mapping(node, deep=True)


_Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping)

_ROW_KEYS = {
    "key1",
    "key2",
    "from",
    "below",
    "amount",
    "rate",
    "offset",
    "pre_divisor",
    "pre_unit",
}


def read_rules(codes: Iterable[RuleCode[Any]] | None = None) -> list[Rule]:
    """指定した種類の定義を読む。指定が無ければ、すべて読む。"""
    selected = RULES.values() if codes is None else codes
    return [_read(code) for code in selected]


def _read(code: RuleCode[Any]) -> Rule:
    path = files("taxrules") / "rules" / f"{code.code}.yaml"
    rule = parse_rule(path.read_text(encoding="utf-8"))
    if (rule.code, rule.date_basis) != (code.code, code.basis.name):
        raise RuleDefinitionError(f"{code.code}: 種類の名前か date_basis が、コードと合わない")
    return rule


def parse_rule(text: str) -> Rule:
    # _Loader は SafeLoader を継いでいる
    data = _mapping(yaml.load(text, Loader=_Loader))  # noqa: S506
    _allow(data, {"code", "name", "date_basis", "sets"}, {"rounding", "rounding_unit"})
    try:
        rounding = Rounding(data["rounding"]) if "rounding" in data else None
    except ValueError as error:
        raise RuleDefinitionError(str(error)) from error
    unit = _integer(data, "rounding_unit")
    code = _text(data, "code")
    return Rule(
        code=code,
        name=_text(data, "name"),
        date_basis=_text(data, "date_basis"),
        rounding=rounding,
        rounding_unit=unit,
        sets=tuple(_rule_set(code, rounding, unit, _mapping(s)) for s in data["sets"]),
    )


def _rule_set(
    code: str, rounding: Rounding | None, unit: int | None, data: dict[str, Any]
) -> RuleSet:
    _allow(data, {"valid_from", "valid_to", "source", "rows"}, set())
    source = _mapping(data["source"])
    _allow(source, {"title", "url"}, set())
    # 終わりが決まっていないことは、書き忘れと区別できるように OPEN と書く
    end = NO_END if data["valid_to"] == "OPEN" else data["valid_to"]
    if type(data["valid_from"]) is not date or type(end) is not date:
        raise RuleDefinitionError(f"{code}: 適用期間は日付で書く")
    return RuleSet(
        code=code,
        valid_from=data["valid_from"],
        valid_to=end,
        source_title=_text(source, "title"),
        source_url=_text(source, "url"),
        rounding=rounding,
        rounding_unit=unit,
        rows=tuple(_row(_mapping(r)) for r in data["rows"]),
    )


def _row(data: dict[str, Any]) -> RuleRow:
    _allow(data, set(), _ROW_KEYS)
    lower = _integer(data, "from")
    return RuleRow(
        key1=_text(data, "key1") if "key1" in data else "",
        key2=_text(data, "key2") if "key2" in data else "",
        lower=0 if lower is None else lower,
        upper=_integer(data, "below"),
        amount=_integer(data, "amount"),
        ratio=_ratio(data["rate"]) if "rate" in data else None,
        offset=_integer(data, "offset"),
        pre_divisor=_integer(data, "pre_divisor"),
        pre_unit=_integer(data, "pre_unit"),
    )


def _ratio(value: object) -> Ratio:
    if not isinstance(value, str) or not (m := re.fullmatch(r"(\d+)/([1-9]\d*)", value)):
        raise RuleDefinitionError(f"率は「分子/分母」で書く: {value!r}")
    return Ratio(int(m[1]), int(m[2]))


def _mapping(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise RuleDefinitionError(f"項目の並びではない: {value!r}")
    return value


def _allow(data: dict[str, Any], required: set[str], optional: set[str]) -> None:
    if missing := required - data.keys():
        raise RuleDefinitionError(f"項目が足りない: {sorted(missing)}")
    if unknown := data.keys() - required - optional:
        raise RuleDefinitionError(f"知らない項目: {sorted(map(str, unknown))}")


def _text(data: dict[str, Any], key: str) -> str:
    value = data[key]
    if not isinstance(value, str) or not value:
        raise RuleDefinitionError(f"{key} は文字で書く: {value!r}")
    return value


def _integer(data: dict[str, Any], key: str) -> int | None:
    if key not in data:
        return None
    value = data[key]
    if type(value) is not int:
        raise RuleDefinitionError(f"{key} は整数で書く: {value!r}")
    return value
