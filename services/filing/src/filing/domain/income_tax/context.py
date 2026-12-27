"""計算の途中で税マスタを引き、根拠を残す。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Protocol

from arithmetic import RuleReference, Step
from taxrules import Basis, RuleCode, RuleSet, TaxYear


class Rules(Protocol):
    """税マスタを引く処理。RuleBook が当てはまる。"""

    def find[B: Basis](self, code: RuleCode[B], on: B) -> RuleSet: ...

    def find_optional[B: Basis](self, code: RuleCode[B], on: B) -> RuleSet | None: ...


class Context:
    def __init__(self, year: int, rules: Rules) -> None:
        self.year = year
        self._rules = rules
        self._steps: list[Step] = []

    def rule(self, code: RuleCode[TaxYear]) -> RuleSet:
        return self._rules.find(code, TaxYear(self.year))

    def rule_optional(self, code: RuleCode[TaxYear], year: int | None = None) -> RuleSet | None:
        return self._rules.find_optional(code, TaxYear(self.year if year is None else year))

    def step(
        self,
        formula: str,
        inputs: Mapping[str, int | str],
        result: int,
        *rules: RuleReference,
        target: str,
    ) -> int:
        """根拠を残して、結果をそのまま返す。

        target は、結果の項目の名前。同じ項目の段階のうち、最後のものの結果が、項目の値になる。
        """
        self._steps.append(Step(formula, dict(inputs), result, rules, target))
        return result

    def total(self, formula: str, parts: Sequence[int], *, target: str) -> int:
        """合計する。2 つ以上あるときだけ、合計の根拠を残す。"""
        if len(parts) < 2:
            return sum(parts)
        inputs = {f"{no} 件目": part for no, part in enumerate(parts, 1)}
        return self.step(formula, inputs, sum(parts), target=target)

    def lookup(
        self,
        formula: str,
        code: RuleCode[TaxYear],
        base: int,
        key1: str = "",
        key2: str = "",
        *,
        target: str,
    ) -> int:
        """段階の表で額を求める。"""
        rule = self.rule(code)
        result = rule.calculate(base, key1, key2)
        reference = rule.reference(rule.at(base, key1, key2))
        return self.step(formula, {"基準の額": base}, result, reference, target=target)

    @property
    def steps(self) -> tuple[Step, ...]:
        return tuple(self._steps)
