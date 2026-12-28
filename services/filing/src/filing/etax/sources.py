"""データにする申告。値を入れた様式に、手続ごとの共通の項目と、データに入れない項目を添える。"""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from typing import Final

from filing.etax import values as v
from filing.types.forms import FilledCell, FilledForm
from filing.types.inputs import Inputs


@dataclass(frozen=True)
class Source:
    """データにする 1 つの申告。所得税と消費税で、作り方が同じになるようにそろえたもの。"""

    forms: tuple[FilledForm, ...]
    # 値の無い、必須の欄の名前
    missing: list[str]
    given: Inputs
    is_refund: bool
    # 手続だけにある、共通の項目
    shared: dict[str, v.Scalar]
    # データに入れない項目と、値の違いの知らせ
    empty: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    # データを作れない欄の名前と、理由
    problems: list[tuple[str, str]] = field(default_factory=list)


def income_tax(
    year: int,
    forms: tuple[FilledForm, ...],
    *,
    missing: list[str],
    given: Inputs,
    is_refund: bool,
) -> Source:
    person = given.taxpayer
    assert person is not None
    family = "、親族" if given.family else ""
    empty = [f"マイナンバー（本人{family}）"]
    if any(x.kind == "REAL_ESTATE" for x in given.other_incomes):
        # 帳簿の付け方の番号。このツールの外の帳簿なので分からない
        empty.append("第一表 収入 不動産の区分")
    return Source(
        forms=forms,
        missing=missing,
        given=given,
        is_refund=is_refund,
        shared={
            "ICHIGATSUIPPI_ADR": person.january_address or person.address,
            # 決算書の業種名の欄も、この項目を指す
            "SHOKUGYO": person.occupation or given.business.business_type,
            "BIRTHDAY": person.birth_date,
            "NENBUN": v.TaxYear(year),
        },
        empty=empty,
    )


def consumption_tax(
    forms: tuple[FilledForm, ...],
    *,
    period: tuple[date, date],
    missing: list[str],
    given: Inputs,
    is_refund: bool,
    not_made: Iterable[tuple[str, str]],
) -> Source:
    """not_made は、要るが作らない書類の、名前と理由。"""
    exact, notes = _with_exact_rates(forms)
    notes += [
        f"{name}は、データに入れていません。別に作ってください（{reason}）"
        for name, reason in not_made
    ]
    return Source(
        forms=exact,
        missing=missing,
        given=given,
        is_refund=is_refund,
        shared={"KAZEI_KIKAN_FROM": period[0], "KAZEI_KIKAN_TO": period[1]},
        empty=["マイナンバー（本人）"],
        notes=notes,
        problems=_unwritable_rates(exact),
    )


# 申告書と付表の組。スキーマは、付表が無くても通る
_SCHEDULES: Final = (
    {"SHA010", "SHB017", "SHB033"},
    {"SHA010", "SHB070"},
    {"SHA020", "SHB047", "SHB067"},
    {"SHA020", "SHB070"},
)


def has_schedules(forms: Iterable[FilledForm]) -> bool:
    """申告書に要る付表がそろっているか。"""
    return {f.form for f in forms} in _SCHEDULES


# 付表 2-3 の、課税売上割合と、その分子と分母
_RATIO, _TAXABLE, _WHOLE = (f"sheets.SHB033.{code}" for code in ("C01", "G44", "G47"))


def _with_exact_rates(forms: Iterable[FilledForm]) -> tuple[tuple[FilledForm, ...], list[str]]:
    """率の欄を小数にした様式と、画面と違う値になる欄の知らせ。

    課税売上割合は、様式では小数第 1 位まで、データでは第 2 位まで書く。どちらも切り捨てる。
    """
    found = tuple(forms)
    amounts = {c.name: c.value or 0 for f in found for c in _cells(f)}
    notes = []
    ratio = None
    if _RATIO in amounts:
        taxable, whole = amounts[_TAXABLE], amounts[_WHOLE]
        ratio = Decimal(taxable * 10_000 // whole if whole else 0) / 100
        notes.append(f"課税売上割合には、小数第 2 位までの {ratio:.2f}% が入ります")

    def exact(cell: FilledCell) -> FilledCell:
        if cell.name == _RATIO:
            return replace(cell, value=ratio)
        if cell.format == "RATE" and isinstance(cell.value, str):
            return replace(cell, value=Decimal(cell.value))
        return cell

    return tuple(_mapped(f, exact) for f in found), notes


def _unwritable_rates(forms: Iterable[FilledForm]) -> list[tuple[str, str]]:
    """e-Tax の率の欄は、0 から 100 までしか書けない。値は直さず、作れない理由にする。"""
    rates = [c.value for f in forms for c in _cells(f) if isinstance(c.value, Decimal)]
    if all(0 <= x <= 100 for x in rates):
        return []
    return [
        (
            "事業区分ごとの売上割合",
            "返品や値引きが売上を超えた事業区分があり、割合が 0〜100% に収まらないので、"
            "e-Tax のデータを作れません。書き方を税務署に確かめて、e-Tax ソフトなどで作ってください",
        )
    ]


def _cells(form: FilledForm) -> Iterator[FilledCell]:
    return (c for page in form.pages for c in page.items if isinstance(c, FilledCell))


def _mapped(form: FilledForm, change: Callable[[FilledCell], FilledCell]) -> FilledForm:
    """1 つだけの欄を変えた様式。消費税の書類には、繰り返しの明細が無い。"""
    return replace(
        form,
        pages=tuple(
            replace(
                page,
                items=tuple(change(x) if isinstance(x, FilledCell) else x for x in page.items),
            )
            for page in form.pages
        ),
    )
