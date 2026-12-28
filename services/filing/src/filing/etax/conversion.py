"""値を入れた様式を、国税庁の形式のデータ（.xtx）に直し、出力の前に検査する。"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

from filing.etax import cross_checks
from filing.etax import values as v
from filing.etax.builder import FieldError, Form, Submission, build, read_fields
from filing.etax.characters import ForbiddenCharacterError, convert
from filing.etax.procedures import Procedure
from filing.etax.schema import Node, find_violations, load_form, tax_offices
from filing.etax.sources import Source
from filing.types.etax import EtaxProblem
from filing.types.forms import FilledCell, FilledRows
from filing.types.inputs import RefundAccount

SOFTWARE: Final = "self-employed-kakuteishinkoku"
# 参照先を選べる欄で使う、個人の場合の指定。消費税の申告書だけにある
_REFERENCES: Final = {
    "person.name": "NOZEISHA_NM",
    "person.name_kana": "NOZEISHA_NM_KN",
    "business.trade_name": "NOZEISHA_YAGO",
    "business.trade_name_kana": "NOZEISHA_YAGO_KN",
}
_IT_LABELS: Final = {
    "ZEIMUSHO": "提出先の税務署",
    "NOZEISHA_ID": "利用者識別番号",
    "NOZEISHA_NM_KN": "氏名（カナ）",
    "NOZEISHA_NM": "氏名",
    "NOZEISHA_ZIP": "郵便番号",
    "NOZEISHA_ADR": "住所",
    "ICHIGATSUIPPI_ADR": "1 月 1 日の住所",
    "NOZEISHA_YAGO_KN": "屋号（カナ）",
    "NOZEISHA_YAGO": "屋号",
    "NOZEISHA_TEL": "電話番号",
    "SHOKUGYO": "職業",
    "KAZEI_KIKAN_FROM": "課税期間（自）",
    "KAZEI_KIKAN_TO": "課税期間（至）",
    "KANPU_KINYUKIKAN": "還付金の受取口座",
    "DAIRI_NM": "依頼している税理士",
}


class FormVersionError(ValueError):
    """様式の定義の版が、手続に含める帳票の版と違う。"""

    def __init__(self, title: str) -> None:
        super().__init__(title)
        self.title = title


@dataclass(frozen=True)
class Made:
    document: bytes | None
    procedure: Procedure
    problems: list[EtaxProblem]
    empty_fields: list[str]
    notes: list[str]


@dataclass
class _Findings:
    problems: list[EtaxProblem] = field(default_factory=list)
    empty: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def invalid(self, label: str, message: str) -> None:
        self.problems.append(
            EtaxProblem(code="schema_validation_failed", field=label, message=message)
        )


def make(source: Source, procedure: Procedure, path: Path, created_on: date) -> Made:
    """データを作って検査する。問題があれば document を空にし、見つかったものをすべて返す。

    path は、手続のスキーマの場所。
    """
    findings = _Findings(notes=list(source.notes))
    it = _it(source, procedure, tax_offices(path), findings)
    findings.problems += [
        EtaxProblem(code="required_field_missing", field=name, message="値がありません")
        for name in source.missing
    ]
    for name, message in source.problems:
        findings.invalid(name, message)
    labels = dict(_IT_LABELS)
    forms: list[Form] = []
    amounts: dict[cross_checks.Key, list[str]] = {}
    # 帳票の順は、手続のスキーマの順とする
    for form in sorted(source.forms, key=lambda f: list(procedure.forms).index(f.form)):
        if procedure.forms[form.form] != form.version:
            raise FormVersionError(form.title)
        tree = load_form(path, procedure.namespace, form.form, form.version)
        converter = _Converter({n.tag: n for n in tree.walk()}, it, findings)
        converted: v.Values = {}
        for page in form.pages:
            for item in page.items:
                prefix = f"{page.title} {item.label}"
                if isinstance(item, FilledRows):
                    rows = [
                        converter.row(row, f"{prefix} {number}")
                        for number, row in enumerate(item.rows, start=1)
                    ]
                    if found := [r for r in rows if r]:
                        converted[item.tag] = found
                    labels |= {tag: f"{prefix} {label}" for tag, label in item.labels.items()}
                else:
                    converted |= converter.row([item], page.title)
                    # 参照の欄の名前は、共通の項目の名前とそろえる
                    labels[item.tag] = prefix
        forms.append(Form(form.form, form.version, converted))
        amounts |= {(form.form, tag): texts for tag, texts in converter.amounts.items()}
    findings.empty = [
        *source.empty,
        *findings.empty,
        *([] if it["NOZEISHA_ID"] else ["利用者識別番号"]),
        "提出年月日",
    ]
    submission = Submission(
        namespace=procedure.namespace,
        procedure_id=procedure.id,
        procedure_version=procedure.version,
        it=it,
        forms=tuple(forms),
        software=SOFTWARE,
        created_on=created_on,
    )
    document = None
    if not findings.problems:
        document = _build(submission, path, procedure, labels, amounts, findings)
    return Made(
        document=None if findings.problems else document,
        procedure=procedure,
        problems=findings.problems,
        empty_fields=findings.empty,
        notes=findings.notes,
    )


def _build(
    submission: Submission,
    path: Path,
    procedure: Procedure,
    labels: dict[str, str],
    amounts: dict[cross_checks.Key, list[str]],
    findings: _Findings,
) -> bytes | None:
    """組み立てて、スキーマ、帳票の間の一致、欄の値との一致を確かめる。"""
    try:
        document = build(submission, path)
    except FieldError as error:
        findings.invalid(labels.get(error.tag, error.tag), error.reason)
        return None
    for violation in find_violations(path, procedure.schema_path, document):
        findings.invalid(labels.get(violation.tag, violation.tag), violation.reason)
    fields = read_fields(document)
    for left, right in cross_checks.find_mismatches(
        fields, {f.form_id for f in submission.forms}, cross_checks.CHECKS[procedure.id]
    ):
        findings.problems.append(
            EtaxProblem(
                code="verification_failed",
                field=labels.get(left[1]),
                message=f"「{labels.get(right[1], right[1])}」と一致しません",
            )
        )
    findings.problems += [
        EtaxProblem(
            code="verification_failed",
            field=labels.get(key[1]),
            message="作ったデータの金額が、書類の欄の値と違います",
        )
        for key, texts in amounts.items()
        if fields.get(key, []) != texts
    ]
    return document


@dataclass
class _Converter:
    """帳票 1 つの欄の値を、スキーマの型に合わせる。"""

    nodes: dict[str, Node]
    it: dict[str, v.Scalar]
    findings: _Findings
    # 読み直して比べる金額。出てくる順に並べる
    amounts: dict[str, list[str]] = field(default_factory=dict)

    def row(self, cells: Iterable[FilledCell], prefix: str) -> v.Values:
        found: v.Values = {}
        for cell in cells:
            value = cell.value
            if value is None:
                continue
            label = f"{prefix} {cell.label}"
            node = self.nodes[cell.tag]
            if len(node.ref_targets) > 1:
                target = _REFERENCES[cell.name]
                if target in self.it:
                    found[cell.tag] = v.Ref(target)
                continue
            if node.ref_targets:
                self._compare(node.ref_targets[0], value, label)
                continue
            made = self._scalar(cell, node, value, label)
            if made is None:
                continue
            found[cell.tag] = made
            if cell.format == "AMOUNT":
                self.amounts.setdefault(cell.tag, []).append(str(value))
        return found

    def _compare(self, target: str, value: Any, label: str) -> None:
        """共通の項目を指す欄。ここの値は書けないので、違うときは知らせる。"""
        shared = self.it.get(target)
        if isinstance(value, str) and isinstance(shared, str) and value != shared:
            self.findings.notes.append(
                f"{label}には、{_IT_LABELS[target]}と同じ「{shared}」が入ります"
            )

    def _scalar(self, cell: FilledCell, node: Node, value: Any, label: str) -> v.Scalar | None:
        match node.base, value:
            case (("kubun" | "kubun2" | "kubun3" | "kubun4"), int()):
                return v.Code(value)
            case "yymmdd", date():
                return value
            case "yymm", date():
                return v.YearMonth(value.year, value.month)
            case "mmdd", date():
                return v.MonthDay(value.month, value.day)
            case "yy", date():
                return v.TaxYear(value.year)
            case "tel-number", str():
                return v.Phone(*value.split("-"))
            case (("kingaku" | "nonNegativeType"), int()):
                return value
            case "decimalType", Decimal():
                return value
            case "decimalType", str():
                # 一括償却の 1/3 は、小数の欄に書けない
                self.findings.empty.append(f"{label}（{value}）")
                return None
            case _, (str() | int()):
                return _text(str(value), label, self.findings)
        raise TypeError(f"{cell.tag} の値の型が、スキーマと合わない")


def _text(text: str, label: str, findings: _Findings) -> str:
    try:
        return convert(text)
    except ForbiddenCharacterError as error:
        shown = "、".join(f"「{c}」" for c in error.characters)
        findings.invalid(label, f"e-Tax で使えない文字があります：{shown}")
        return ""


def _it(
    source: Source,
    procedure: Procedure,
    offices: dict[str, str],
    findings: _Findings,
) -> dict[str, v.Scalar]:
    """帳票に共通の項目。"""
    person, business = source.given.taxpayer, source.given.business
    assert person is not None
    office = person.tax_office.strip().removesuffix("税務署")
    if office not in offices:
        findings.invalid(
            _IT_LABELS["ZEIMUSHO"], "税務署の名前を確かめてください（例：麹町）。一覧にありません"
        )
    texts = {
        "NOZEISHA_ID": person.etax_user_id or "",
        "NOZEISHA_NM_KN": person.name_kana,
        "NOZEISHA_NM": person.name,
        "NOZEISHA_ADR": person.address,
        "NOZEISHA_YAGO": business.trade_name,
        "NOZEISHA_YAGO_KN": business.trade_name_kana if business.trade_name else "",
        "DAIRI_NM": business.accountant_name,
        **{name: x for name, x in source.shared.items() if isinstance(x, str)},
    }
    first, last = person.postal_code.split("-")
    found: dict[str, v.Scalar] = {
        name: _text(text, _IT_LABELS[name], findings)
        for name, text in texts.items()
        if text or name == "NOZEISHA_ID"
    }
    found |= {
        "ZEIMUSHO": v.TaxOffice(offices.get(office, ""), office),
        "NOZEISHA_ZIP": v.ZipCode(first, last),
        "TETSUZUKI": v.Procedure(procedure.id, procedure.name),
        "SHINKOKU_KBN": v.Code(1, "確定"),
        **{name: x for name, x in source.shared.items() if not isinstance(x, str)},
    }
    if person.phone:
        found["NOZEISHA_TEL"] = v.Phone(*person.phone.split("-"))
    if (
        person.refund_account
        and source.is_refund
        and (account := _account(person.refund_account, findings))
    ):
        found["KANPU_KINYUKIKAN"] = account
    return found


_BANK_KINDS = (
    ("農業協同組合", "4"),
    ("漁業協同組合", "5"),
    ("農協", "4"),
    ("漁協", "5"),
    ("銀行", "1"),
    ("金庫", "2"),
    ("組合", "3"),
)
_BRANCH_KINDS = (("本店", "1"), ("支店", "2"), ("本所", "3"), ("支所", "4"), ("出張所", "5"))
_ACCOUNT_KINDS = {"ORDINARY": 1, "CURRENT": 2, "TAX_RESERVE": 3, "SAVINGS": 6}


def _split_kind(name: str, kinds: tuple[tuple[str, str], ...]) -> tuple[str, str | None]:
    """「架空銀行」を、様式の書き方の「架空」と銀行の番号に分ける。"""
    for suffix, code in kinds:
        if name.endswith(suffix):
            return name.removesuffix(suffix) or name, code
    return name, None


def _account(account: RefundAccount, findings: _Findings) -> v.BankAccount | v.PostalAccount | None:
    label = _IT_LABELS["KANPU_KINYUKIKAN"]
    if account.is_postal:
        if account.postal_symbol:
            return v.PostalAccount(account.postal_symbol, account.account_number)
        findings.empty.append(f"{label}（ゆうちょ銀行の記号と番号）")
        return None
    assert account.account_type is not None
    bank, bank_kind = _split_kind(account.bank_name.strip(), _BANK_KINDS)
    branch, branch_kind = _split_kind(account.branch_name.strip(), _BRANCH_KINDS)
    unknown = [
        name
        for name, kind in ((account.bank_name, bank_kind), (account.branch_name, branch_kind))
        if name and kind is None
    ]
    if unknown:
        findings.empty.append(f"{label}の「{'」「'.join(unknown)}」の区分（銀行、支店など）")
    return v.BankAccount(
        bank=_text(bank, label, findings),
        bank_kind=bank_kind,
        branch=_text(branch, label, findings),
        branch_kind=branch_kind,
        kind=_ACCOUNT_KINDS[account.account_type],
        number=account.account_number,
    )
