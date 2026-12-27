"""税マスタの値を、画面に出す文字にする。計算には使わない。"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from functools import cache
from importlib.resources import files
from typing import Any

import yaml
from arithmetic import Ratio, Rounding

from taxrules.codes import RULES
from taxrules.model import Rule
from taxrules.source import read_rules

_ROUNDINGS = {Rounding.FLOOR: "切捨て", Rounding.CEIL: "切上げ", Rounding.HALF_UP: "四捨五入"}


@cache
def _names() -> dict[str, Any]:
    text = (files("taxrules") / "names.yaml").read_text(encoding="utf-8")
    found: dict[str, Any] = yaml.safe_load(text)
    return found


def _of(group: str, code: str, key: str) -> str | None:
    """種類だけの名前があれば、共通の名前より優先する。"""
    names: dict[str, str] = _names()[group]
    return names.get(f"{code}.{key}") or names.get(key)


@cache
def _rule(code: str) -> Rule:
    return read_rules([RULES[code]])[0]


def rule_name(code: str) -> str:
    return _rule(code).name


def note(code: str) -> str | None:
    found: str | None = _names()["notes"].get(code)
    return found


def key_name(code: str, key: str) -> str:
    """区分の名前。名前が無ければ、区分をそのまま返す。"""
    if key.isdigit() and code in _names()["number_keys"]:
        return f"{key} 年"
    return _of("keys", code, key) or key


def row_name(code: str, *keys: str) -> str:
    return "、".join(key_name(code, key) for key in keys if key)


def rounding_text(code: str) -> str | None:
    rule = _rule(code)
    if rule.rounding is None or rule.rounding_unit is None:
        return None
    name = _names()["rounding_units"].get(code, "円")
    return f"{rule.rounding_unit:,} {name}未満{_ROUNDINGS[rule.rounding]}"


def value_text(code: str, values: Mapping[str, int | str]) -> str:
    """RuleSet.reference の値から、金額や率を書く。区分と範囲は含まない。"""
    if "amount" in values:
        names: dict[str, str] = _names()["units"]
        unit = names.get(f"{code}.{values.get('key1', '')}") or names.get(code) or "円"
        return f"{values['amount']:,} {unit}"
    if "rate" not in values:
        return ""
    num, den = map(int, str(values["rate"]).split("/"))
    text = _rate(Ratio(num, den))
    if "pre_divisor" in values:
        text = f"（額 ÷ {values['pre_divisor']}、{values['pre_unit']:,} 円未満切捨て）× {text}"
    offset = int(values.get("offset", 0))
    if offset:
        text += f" {'−' if offset < 0 else '＋'} {abs(offset):,} 円"
    return text


def _rate(ratio: Ratio) -> str:
    """割り切れる率は % で書き、割り切れなければ分数のままにする。"""
    percent = Decimal(ratio.num * 100) / ratio.den
    if percent * ratio.den != ratio.num * 100 or percent != round(percent, 4):
        return f"{ratio.num}/{ratio.den}"
    return f"{percent.normalize():f}%"


def reference_text(code: str, values: Mapping[str, int | str]) -> str:
    """計算の根拠に出す、使った値。端数処理だけの種類では、その処理。"""
    keys = [str(values[k]) for k in ("key1", "key2") if k in values]
    lower, upper = values.get("lower"), values.get("upper")
    band = band_text(int(lower or 0), None if upper is None else int(upper))
    parts = [row_name(code, *keys), band, value_text(code, values)]
    return "　".join(p for p in parts if p) or rounding_text(code) or ""


def band_text(lower: int, upper: int | None) -> str:
    """額の範囲。lower 以上 upper 未満を、国税庁の表に合わせて「超」「以下」でも書く。"""
    parts = []
    if lower:
        parts.append(f"{lower - 1:,} 円超" if _is_after(lower) else f"{lower:,} 円以上")
    if upper is not None:
        parts.append(f"{upper - 1:,} 円以下" if _is_after(upper) else f"{upper:,} 円未満")
    return " ".join(parts)


def _is_after(amount: int) -> bool:
    """「超、以下」の表の境目に、1 円を足した額か。"""
    return amount > 1 and amount % 10 == 1
