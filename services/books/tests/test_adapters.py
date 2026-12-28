"""登録したすべての形式に、同じ検査をする。形式を足しても、このファイルは変えない。

検査に使う CSV と正しい結果は、testdata/formats に置く。README の例も、同じ検査に通す。
"""

import csv
import io
import json
import re
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, fields
from datetime import date
from enum import StrEnum
from importlib import import_module
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from books.adapters import registry
from books.adapters.adapter import Adapter, Match
from books.adapters.csv_file import ENCODING, HeaderCsv, Row
from books.adapters.errors import InvalidFile
from books.adapters.registry import StatementFormat
from books.domain.statement import Direction, KindCode, LineState, Nature, Statement, StatementLine
from conftest import Api

ROOT = Path(__file__).parents[3]
FORMATS = ROOT / "testdata" / "formats"
SYNTHETIC = ROOT / "testdata" / "synthetic"
ADAPTERS = Path(registry.__file__).parent
# 形式ではない、共通の部品
SHARED = {"__init__", "adapter", "csv_file", "errors", "registry"}
README = (ADAPTERS / "README.md").read_text()


@dataclass(frozen=True)
class Example:
    adapter: Adapter
    content: bytes
    expected: dict[str, Any]


def _registered(found: StatementFormat) -> Example:
    path = FORMATS / found.value
    return Example(
        found.adapter,
        path.with_suffix(".csv").read_bytes(),
        json.loads(path.with_suffix(".json").read_text()),
    )


def _block(language: str) -> str:
    """README の、その言語のコードの例。1 つだけある。"""
    (found,) = re.findall(rf"^```{language}\n(.*?)^```$", README, re.M | re.S)
    assert isinstance(found, str)
    return found


def _in_readme() -> Example:
    names: dict[str, Any] = {}
    exec(compile(_block("python"), "README.md", "exec"), names)  # noqa: S102
    return Example(names["ADAPTER"], _block("csv").encode(ENCODING), json.loads(_block("json")))


EXAMPLES: dict[str, Callable[[], Example]] = {
    **{f.value: lambda f=f: _registered(f) for f in StatementFormat},
    "README": _in_readme,
}


@pytest.fixture(params=EXAMPLES)
def example(request: pytest.FixtureRequest) -> Example:
    return EXAMPLES[request.param]()


def _errors(adapter: Adapter, content: bytes) -> list[tuple[int, str]]:
    with pytest.raises(InvalidFile) as raised:
        adapter.parse(content)
    return raised.value.errors


def _rows(content: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(content.decode(ENCODING), newline="")))


def _dump(rows: list[list[str]]) -> bytes:
    out = io.StringIO()
    csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\r\n").writerows(rows)
    return out.getvalue().encode(ENCODING)


def _line(line: StatementLine) -> dict[str, Any]:
    """空の項目、確定を表す state、raw を除いた、明細の中身。"""
    values = {f.name: getattr(line, f.name) for f in fields(line) if f.name != "raw"}
    if line.state == LineState.CONFIRMED:
        del values["state"]
    return {
        k: v.isoformat() if isinstance(v, date) else v for k, v in values.items() if v is not None
    }


def _content(statement: Statement) -> dict[str, Any]:
    return {
        "account_label": statement.account_label,
        "period": [statement.period_from.isoformat(), statement.period_to.isoformat()],
        "exported_on": statement.exported_on.isoformat(),
        "opening_amount": statement.opening_amount,
        "closing_amount": statement.closing_amount,
        "checks": list(statement.checks),
        "lines": [_line(x) for x in statement.lines],
    }


# 登録


def test_every_adapter_is_registered_under_its_file_name() -> None:
    names = {p.stem for p in ADAPTERS.glob("*.py")} - SHARED
    # 変数の名前が ADAPTER でなければ、ここで止まる
    written = {name: import_module(f"books.adapters.{name}").ADAPTER for name in names}
    registered = {f.value: f.adapter for f in StatementFormat}
    assert written.keys() == registered.keys(), "registry.py の StatementFormat と合いません"
    assert all(written[name] is adapter for name, adapter in registered.items())
    assert len({a.label for a in registered.values()}) == len(registered)


def test_codes_are_unique_and_kept() -> None:
    codes = [f.value for f in StatementFormat]
    assert len(set(codes)) == len(codes)
    assert all(re.fullmatch(r"[a-z][a-z0-9_]*", c) for c in codes)
    # 取り込んだファイルの記録に残っている名前。消したり変えたりしない
    assert {"gmo_aozora_zengin_csv", "gmo_aozora_csv", "gmo_aozora_debit_csv"} <= set(codes)


def test_every_format_has_example_files() -> None:
    wanted = {f"{f.value}{suffix}" for f in StatementFormat for suffix in (".csv", ".json")}
    assert {p.name for p in FORMATS.iterdir()} == wanted | {"README.md"}


# 判定


def test_only_its_own_adapter_accepts_the_file(example: Example) -> None:
    assert example.adapter.detect(example.content) != Match.NO
    others = [f for f in StatementFormat if f.adapter is not example.adapter]
    assert [f.value for f in others if f.adapter.detect(example.content) == Match.YES] == []


@pytest.mark.parametrize("path", sorted(SYNTHETIC.glob("*.csv")), ids=lambda p: p.name)
def test_one_adapter_accepts_each_synthetic_file(path: Path) -> None:
    content = path.read_bytes()
    assert sum(f.adapter.detect(content) == Match.YES for f in StatementFormat) == 1


@pytest.mark.parametrize("content", [b"", b"\r\n", b"\x81", b'"', b"a,b\r\n1,2\r\n", b"\x00\xff"])
def test_unknown_content_is_refused(example: Example, content: bytes) -> None:
    assert example.adapter.detect(content) == Match.NO
    _errors(example.adapter, content)


# 読み取り


def test_reads_the_expected_lines(example: Example) -> None:
    expected = {k: v for k, v in example.expected.items() if k != "broken"}
    assert _content(example.adapter.parse(example.content)) == expected


def test_lines_follow_the_common_rules(example: Example) -> None:
    statement = example.adapter.parse(example.content)
    rows = _rows(example.content)
    lines = statement.lines
    assert all(list(x.raw) == rows[x.row_no - 1] for x in lines)
    assert len({x.row_no for x in lines}) == len(lines)
    assert all(x.amount > 0 for x in lines)
    assert all(a.line_date <= b.line_date for a, b in pairwise(lines))
    assert all(statement.period_from <= x.line_date <= statement.period_to for x in lines)
    assert "" not in {getattr(x, f.name) for x in lines for f in fields(x) if f.name != "raw"}
    # 文字列のままだと、型検査が値の誤りを見つけられない
    assert all(isinstance(v, StrEnum) for x in lines for v in (x.direction, x.kind_code, x.state))
    if example.adapter.nature == Nature.LEDGER:
        assert all(x.state == LineState.CONFIRMED for x in lines)
    # 残高は、すべての明細にあるか、すべてに無いか
    balances = [x.balance_amount for x in lines]
    if statement.opening_amount is None:
        assert set(balances) == {None}
    else:
        balance = statement.opening_amount
        for line in lines:
            balance += line.signed_amount
            assert line.balance_amount == balance
        assert statement.closing_amount == balance


# 壊れたファイル


def test_broken_values_are_reported_with_the_row(example: Example) -> None:
    broken = example.expected["broken"]
    assert broken, "壊れた値の例が要ります"
    for case in broken:
        lines = example.content.decode(ENCODING).split("\n")
        before = lines[case["row_no"] - 1]
        assert before.count(case["replace"]) == 1, f"1 か所に決まりません: {case}"
        lines[case["row_no"] - 1] = before.replace(case["replace"], case["with"])
        errors = _errors(example.adapter, "\n".join(lines).encode(ENCODING))
        found = [reason for no, reason in errors if no == case["row_no"]]
        assert any(case["reason"] in reason for reason in found), (case, errors)


def test_damaged_rows_are_reported_with_the_row(example: Example) -> None:
    newline = b"\r\n" if b"\r\n" in example.content else b"\n"
    lines = example.content.removesuffix(newline).split(newline)
    # 1 行目が壊れると、別の形式になる
    for no in range(2, len(lines) + 1):
        for damage in (b',"x"', b"\x81"):
            damaged = [*lines[: no - 1], lines[no - 1] + damage, *lines[no:], b""]
            assert no in {row for row, _ in _errors(example.adapter, newline.join(damaged))}


def test_unreadable_rows_are_not_skipped(example: Example) -> None:
    rows = _rows(example.content)
    for line in example.adapter.parse(example.content).lines:
        extra = ["x"] * len(line.raw)
        content = _dump([*rows[: line.row_no], extra, *rows[line.row_no :]])
        assert _errors(example.adapter, content)


def test_any_value_gives_lines_or_errors(example: Example) -> None:
    """どんな値でも、InvalidFile のほかの例外を出さない。"""
    rows = _rows(example.content)
    for y, row in enumerate(rows):
        for x in range(len(row)):
            for value in ("", " ", "x", "-1", "０", "99999999999999999999"):
                changed = [list(r) for r in rows]
                changed[y][x] = value
                with suppress(InvalidFile):
                    lines = example.adapter.parse(_dump(changed)).lines
                    assert all(line.amount > 0 for line in lines)


# API


@pytest.mark.parametrize("found", StatementFormat, ids=lambda f: f.value)
def test_file_can_be_imported(api: Api, found: StatementFormat) -> None:
    """アダプタと登録のほかは変えずに、取り込める。"""
    example = _registered(found)
    detected = api.upload(example.content, 422, dry_run=True)["detected"]
    assert (detected["format"], detected["format_name"]) == (found.value, found.adapter.label)
    account = {"external_account_hash": detected["external_account_hash"]}
    bank = {"name": "口座", "nature": "LEDGER", "ledger_account_code": "ordinary_deposit"}
    if found.adapter.nature == Nature.DETAIL:
        parent = api.post("/import-sources", bank)["id"]
        source = api.post(
            "/import-sources", {"name": "内訳", "nature": "DETAIL", "parent_source_id": parent}
        )
    else:
        source = api.post("/import-sources", {**bank, **account})
    result = api.upload(example.content, 201, source_id=source["id"])
    assert result["new_count"] == len(example.expected["lines"])
    assert (result["format"], result["format_name"]) == (found.value, found.adapter.label)
    assert api.get("/imports")["items"][0]["format"] == found.value


# README


def test_readme_describes_every_item() -> None:
    """明細の項目か取引区分を足したら、README の表も直す。"""
    items, kinds = (
        README.split(f"# {name}\n")[1].split("\n#")[0] for name in ("明細の項目", "取引区分")
    )
    names = re.compile(r"^\| `(\w+)` \|", re.M)
    assert names.findall(items) == [f.name for f in fields(StatementLine)]
    assert set(names.findall(kinds)) - {"KindCode"} == set(KindCode)


# 共通の部品


@pytest.mark.parametrize("amount", ["0", "-500"])
def test_amount_must_be_positive_whatever_the_format_checks(amount: str) -> None:
    """金額と区分が別の列の形式で、額の確認を書き忘れても、行の番号つきの誤りになる。"""

    def read_line(row: Row) -> StatementLine:
        return StatementLine(
            row_no=row.no,
            line_date=row.day("日付"),
            direction=row.choice("区分", {"入": Direction.IN, "出": Direction.OUT}, Direction.IN),
            amount=row.required_number("金額") or 0,
            kind_code=KindCode.OTHER,
            raw=tuple(row.values),
        )

    adapter = HeaderCsv(
        label="架空",
        nature=Nature.LEDGER,
        header=("日付", "区分", "金額"),
        has_balance=False,
        read_line=read_line,
    )
    content = _dump([["日付", "区分", "金額"], ["20260410", "出", "1"], ["20260411", "出", amount]])
    assert _errors(adapter, content) == [(3, "金額が 0 以下です")]
