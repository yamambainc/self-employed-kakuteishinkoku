"""引いた値と、その検査。データベースにもファイルにも触れない。"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from itertools import groupby, pairwise

from arithmetic import Ratio, Rounding, RuleReference, divide, round_to_unit

from taxrules.basis import BASES, Basis, TaxYear
from taxrules.codes import RuleCode

NO_END = date(9999, 12, 31)


class RuleDefinitionError(ValueError):
    """税マスタの定義の誤り。"""


class RuleMissingError(LookupError):
    """日付に当たる適用期間が無い。"""

    def __init__(self, code: str, day: date) -> None:
        super().__init__(f"税マスタに値が無い: {code}（{day.isoformat()}）")
        self.code = code
        self.day = day


class RuleRowMissingError(LookupError):
    """適用期間はあるが、区分や額に当たる行が無い。"""


@dataclass(frozen=True)
class RuleRow:
    """区分 key1、key2 の、額が lower 以上 upper 未満のときの値。

    値は amount か、基準の額に掛ける ratio のどちらか。offset は ratio を掛けたあとに足す。
    """

    key1: str = ""
    key2: str = ""
    lower: int = 0
    upper: int | None = None
    amount: int | None = None
    ratio: Ratio | None = None
    offset: int | None = None
    pre_divisor: int | None = None
    pre_unit: int | None = None

    def require_amount(self) -> int:
        if self.amount is None:
            raise RuleRowMissingError(f"金額の値を持たない行: {self.key1} {self.key2}")
        return self.amount

    def require_ratio(self) -> Ratio:
        if self.ratio is None:
            raise RuleRowMissingError(f"率を持たない行: {self.key1} {self.key2}")
        return self.ratio


@dataclass(frozen=True)
class RuleSet:
    """1 つの種類の、1 つの適用期間。id は、データベースから引いたときだけ入る。"""

    code: str
    valid_from: date
    valid_to: date
    source_title: str
    source_url: str
    rounding: Rounding | None
    rounding_unit: int | None
    rows: tuple[RuleRow, ...]
    id: str | None = None

    def row(self, key1: str = "", key2: str = "") -> RuleRow:
        """区分の行。段階のある区分には使えない。"""
        found = [r for r in self.rows if (r.key1, r.key2) == (key1, key2)]
        if len(found) != 1:
            raise RuleRowMissingError(
                f"{self.code}: 区分 {key1!r}, {key2!r} の行が 1 つに決まらない"
            )
        return found[0]

    def at(self, base: int, key1: str = "", key2: str = "") -> RuleRow:
        """区分の行のうち、額 base が入る段階。"""
        for row in self.rows:
            inside = row.lower <= base and (row.upper is None or base < row.upper)
            if inside and (row.key1, row.key2) == (key1, key2):
                return row
        raise RuleRowMissingError(f"{self.code}: 区分 {key1!r}, {key2!r} に額 {base} の段階が無い")

    def amount(self, key1: str = "", key2: str = "") -> int:
        return self.row(key1, key2).require_amount()

    def ratio(self, key1: str = "", key2: str = "") -> Ratio:
        return self.row(key1, key2).require_ratio()

    def round(self, numerator: int, denominator: int = 1) -> int:
        """この種類の端数処理で割る。"""
        if self.rounding is None or self.rounding_unit is None:
            raise RuleDefinitionError(f"{self.code}: 端数処理が決まっていない")
        return divide(numerator, denominator, self.rounding, self.rounding_unit)

    def calculate(self, base: int, key1: str = "", key2: str = "") -> int:
        """段階を引いて、額を求める。式の途中では丸めない。"""
        row = self.at(base, key1, key2)
        if row.amount is not None:
            return row.amount
        ratio = row.require_ratio()
        if row.pre_divisor is not None and row.pre_unit is not None:
            base = divide(base, row.pre_divisor, Rounding.FLOOR, row.pre_unit)
        return self.round(base * ratio.num + (row.offset or 0) * ratio.den, ratio.den)

    def reference(self, row: RuleRow | None = None) -> RuleReference:
        """計算の根拠に残す形にする。"""
        values: dict[str, int | str] = {}
        if row is not None:
            for name in ("key1", "key2", "amount", "offset", "pre_divisor", "pre_unit"):
                if (value := getattr(row, name)) not in (None, ""):
                    values[name] = value
            if row.lower or row.upper is not None:
                values["lower"] = row.lower
            if row.upper is not None:
                values["upper"] = row.upper
            if row.ratio is not None:
                values["rate"] = f"{row.ratio.num}/{row.ratio.den}"
        return RuleReference(
            self.code, self.valid_from, self.valid_to, values, self.source_title, self.source_url
        )


@dataclass(frozen=True)
class Rule:
    code: str
    name: str
    date_basis: str
    rounding: Rounding | None
    rounding_unit: int | None
    sets: tuple[RuleSet, ...]

    def __post_init__(self) -> None:
        _check(self)

    def on(self, day: date) -> RuleSet | None:
        return next((s for s in self.sets if s.valid_from <= day <= s.valid_to), None)


class RuleBook:
    """メモリ上の税マスタ。計算のテストで、データベースを使わずに同じ値を引く。"""

    def __init__(self, rules: Iterable[Rule]) -> None:
        self._rules: Mapping[str, Rule] = {rule.code: rule for rule in rules}

    def find_optional[B: Basis](self, code: RuleCode[B], on: B) -> RuleSet | None:
        code.check(on)
        if code.code not in self._rules:
            raise RuleMissingError(code.code, on.day)
        return self._rules[code.code].on(on.day)

    def find[B: Basis](self, code: RuleCode[B], on: B) -> RuleSet:
        found = self.find_optional(code, on)
        if found is None:
            raise RuleMissingError(code.code, on.day)
        return found


def _check(rule: Rule) -> None:
    def fail(message: str) -> RuleDefinitionError:
        return RuleDefinitionError(f"{rule.code}: {message}")

    if rule.date_basis not in BASES:
        raise fail(f"date_basis が正しくない: {rule.date_basis}")
    if (rule.rounding is None) != (rule.rounding_unit is None):
        raise fail("rounding と rounding_unit は両方書く")
    if rule.rounding_unit is not None:
        round_to_unit(0, Rounding.FLOOR, rule.rounding_unit)
    if not rule.sets:
        raise fail("適用期間が無い")
    for rule_set in rule.sets:
        _check_set(rule, rule_set, fail)
    for before, after in pairwise(sorted(rule.sets, key=lambda s: s.valid_from)):
        if after.valid_from <= before.valid_to:
            raise fail(f"適用期間が重なる: {after.valid_from}")


def _check_set(rule: Rule, rule_set: RuleSet, fail: _Fail) -> None:
    start, end = rule_set.valid_from, rule_set.valid_to
    if start > end:
        raise fail(f"適用期間の始まりが終わりより後: {start}")
    if rule.date_basis == TaxYear.name and (
        (start.month, start.day) != (1, 1) or (end.month, end.day) != (12, 31)
    ):
        raise fail(f"年分の適用期間は、1 月 1 日から 12 月 31 日の区切りにする: {start}")
    if not rule_set.source_title or not rule_set.source_url.startswith("https://"):
        raise fail(f"出典が無い: {start}")
    if not rule_set.rows and rule.rounding is None:
        raise fail(f"値が無い: {start}")
    for row in rule_set.rows:
        _check_row(row, fail)
    ordered = sorted(rule_set.rows, key=lambda r: (r.key1, r.key2, r.lower))
    for (key1, key2), group in groupby(ordered, key=lambda r: (r.key1, r.key2)):
        bands = list(group)
        label = f"{start} {key1} {key2}".rstrip()
        if bands[0].lower != 0 or bands[-1].upper is not None:
            raise fail(f"段階が 0 円から上限なしまでを覆っていない: {label}")
        if any(a.upper != b.lower for a, b in pairwise(bands)):
            raise fail(f"段階にすき間か重なりがある: {label}")


def _check_row(row: RuleRow, fail: _Fail) -> None:
    label = f"{row.key1} {row.key2}".strip()
    if row.lower < 0 or (row.upper is not None and row.upper <= row.lower):
        raise fail(f"段階の上限が下限以下: {label}")
    if row.amount is not None and row.ratio is not None:
        raise fail(f"金額と率の両方がある: {label}")
    if row.ratio is None and (row.offset, row.pre_divisor, row.pre_unit) != (None, None, None):
        raise fail(f"率の無い行に、率を使う式がある: {label}")
    if (row.pre_divisor is None) != (row.pre_unit is None):
        raise fail(f"pre_divisor と pre_unit は両方書く: {label}")
    if any(v is not None and v <= 0 for v in (row.pre_divisor, row.pre_unit)):
        raise fail(f"pre_divisor と pre_unit は正の数にする: {label}")


type _Fail = Callable[[str], RuleDefinitionError]
