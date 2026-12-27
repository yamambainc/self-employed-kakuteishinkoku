"""e-Tax のデータ（.xtx）の組み立て、出力の前の検査、保存。"""

import io
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

from service_platform import documents as stored
from service_platform.api import Output
from service_platform.clock import now_utc, today_jst
from service_platform.files import receive
from service_platform.ids import new_id
from service_platform.problems import conflict, unprocessable

from filing.etax import cross_checks, procedures
from filing.etax import values as v
from filing.etax.builder import FieldError, Form, Submission, build, read_fields
from filing.etax.characters import ForbiddenCharacterError, convert
from filing.etax.procedures import Kind, Procedure
from filing.etax.schema import Node, find_violations, load_form, tax_offices
from filing.forms.definition import Cell, Rows
from filing.forms.render import cell_value, used_pages
from filing.services import Services
from filing.store import schema
from filing.usecase import calculation, form_values, reports
from filing.usecase.context import Context
from filing.usecase.input_types import RefundAccount
from filing.usecase.years import get_year

SOFTWARE: Final = "self-employed-kakuteishinkoku"
MEDIA_TYPE: Final = "application/xml"
INSTALL_COMMAND: Final = "docker compose run --rm filing python -m filing.schemas install"
FILE_NAMES: Final[dict[Kind, str]] = {"income-tax": "所得税の申告"}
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
    "KANPU_KINYUKIKAN": "還付金の受取口座",
    "DAIRI_NM": "依頼している税理士",
}


class EtaxProblem(Output):
    """データを作れない理由。field は、直す欄の名前。"""

    code: str
    field: str | None
    message: str


class EtaxCheck(Output):
    file_name: str
    procedure_version: str
    can_export: bool
    problems: list[EtaxProblem]
    # データに入れていない項目。e-Tax ソフトなどで入力する
    empty_fields: list[str]
    # 画面の値と違う形で入る欄
    notes: list[str]


@dataclass(frozen=True)
class Made:
    document: bytes | None
    file_name: str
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


def file_name(year: int, kind: Kind) -> str:
    return f"{year}年分_{FILE_NAMES[kind]}.xtx"


def ready(root: Path, kind: Kind, year: int) -> tuple[Procedure, Path]:
    """使う版の組と、取り込んだスキーマの場所。"""
    procedure = procedures.find(kind, year, today_jst())
    if procedure is None:
        raise conflict(
            "etax_not_supported",
            f"{year} 年分の e-Tax のデータに、まだ対応していません。転記の一覧を使ってください",
        )
    path = procedures.installed(root, procedure)
    if path is None:
        raise conflict(
            "schema_not_installed",
            "e-Tax のスキーマを取り込んでいません。次のコマンドを実行してください",
            command=INSTALL_COMMAND,
        )
    return procedure, path


# 組み立て


def make(calculated: calculation.Calculated, kind: Kind, procedure: Procedure, path: Path) -> Made:
    """データを作って検査する。問題があれば document を空にし、見つかったものをすべて返す。"""
    prepared = [
        reports.build(calculated, name, "FINAL")
        for name in reports.names(calculated.closing.return_type)
    ]
    findings = _Findings()
    values = form_values.build(calculated)
    it = _it(calculated, procedure, tax_offices(path), findings)
    labels = dict(_IT_LABELS)
    forms: list[Form] = []
    amounts: dict[cross_checks.Key, list[str]] = {}
    # 帳票の順は、手続のスキーマの順とする
    for found in sorted(prepared, key=lambda p: list(procedure.forms).index(p.forms[0].form)):
        form = found.forms[0]
        if procedure.forms[form.form] != form.version:
            raise conflict("etax_not_supported", f"{form.title}の版が、e-Tax の版と合いません")
        findings.problems += [
            EtaxProblem(code="required_field_missing", field=name, message="値がありません")
            for name in found.rendered.missing
        ]
        tree = load_form(path, procedure.namespace, form.form, form.version)
        converter = _Converter({n.tag: n for n in tree.walk()}, it, findings)
        converted: v.Values = {}
        for page in used_pages(form, values):
            for item in page.items:
                prefix = f"{page.title} {item.label}"
                if isinstance(item, Rows):
                    rows = values
                    for name in item.rows.split("."):
                        rows = rows[name]
                    converted_rows = [
                        converter.row(item.fields, row, f"{prefix} {number}")
                        for number, row in enumerate(rows, start=1)
                    ]
                    if converted_rows := [r for r in converted_rows if r]:
                        converted[item.tag] = converted_rows
                    labels |= {c.tag: f"{prefix} {c.label}" for c in item.fields}
                else:
                    converted |= converter.row([item], values, page.title)
                    labels[item.tag] = prefix
        forms.append(Form(form.form, form.version, converted))
        amounts |= {(form.form, tag): texts for tag, texts in converter.amounts.items()}
    _empty_fields(calculated, it, findings)
    submission = Submission(
        namespace=procedure.namespace,
        procedure_id=procedure.id,
        procedure_version=procedure.version,
        it=it,
        forms=tuple(forms),
        software=SOFTWARE,
        created_on=today_jst(),
    )
    document = None
    if not findings.problems:
        document = _build(submission, path, procedure, labels, amounts, findings)
    return Made(
        document=None if findings.problems else document,
        file_name=file_name(calculated.year, kind),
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
        fields, {f.form_id for f in submission.forms}, cross_checks.PAIRS[procedure.id]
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

    def row(self, cells: Any, values: Any, prefix: str) -> v.Values:
        found: v.Values = {}
        for cell in cells:
            value = cell_value(cell, values)
            if value is None:
                continue
            label = f"{prefix} {cell.label}"
            node = self.nodes[cell.tag]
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

    def _scalar(self, cell: Cell, node: Node, value: Any, label: str) -> v.Scalar | None:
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
    calculated: calculation.Calculated,
    procedure: Procedure,
    offices: dict[str, str],
    findings: _Findings,
) -> dict[str, v.Scalar]:
    """帳票に共通の項目。"""
    person, business = calculated.inputs.taxpayer, calculated.inputs.business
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
        "ICHIGATSUIPPI_ADR": person.january_address or person.address,
        "NOZEISHA_YAGO": business.trade_name,
        "NOZEISHA_YAGO_KN": business.trade_name_kana if business.trade_name else "",
        # 決算書の業種名の欄も、この項目を指す
        "SHOKUGYO": person.occupation or business.business_type,
        "DAIRI_NM": business.accountant_name,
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
        "BIRTHDAY": person.birth_date,
        "TETSUZUKI": v.Procedure(procedure.id, procedure.name),
        "NENBUN": v.TaxYear(calculated.year),
        "SHINKOKU_KBN": v.Code(1, "確定"),
    }
    if person.phone:
        found["NOZEISHA_TEL"] = v.Phone(*person.phone.split("-"))
    if (
        person.refund_account
        and calculated.result.settlement.refundable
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


def _empty_fields(
    calculated: calculation.Calculated, it: dict[str, v.Scalar], findings: _Findings
) -> None:
    family = "、親族" if calculated.inputs.family else ""
    findings.empty.insert(0, f"マイナンバー（本人{family}）")
    if any(x.kind == "REAL_ESTATE" for x in calculated.inputs.other_incomes):
        # 帳簿の付け方の番号。このツールの外の帳簿なので分からない
        findings.empty.append("第一表 収入 不動産の区分")
    if not it["NOZEISHA_ID"]:
        findings.empty.append("利用者識別番号")
    findings.empty.append("提出年月日")


# 検査の結果、保存、取り出し


def check(ctx: Context, root: Path, year: int, kind: Kind) -> EtaxCheck:
    procedure, path = ready(root, kind, year)
    made = make(reports.checked(ctx, year)[0], kind, procedure, path)
    return EtaxCheck(
        file_name=made.file_name,
        procedure_version=made.procedure.version,
        can_export=made.document is not None,
        problems=made.problems,
        empty_fields=made.empty_fields,
        notes=made.notes,
    )


def require_finalized(ctx: Context, year: int) -> None:
    if get_year(ctx, year).state != "FINALIZED":
        raise conflict(
            "filing_not_finalized", f"{year} 年分の申告は確定していません。先に確定してください"
        )


def save(services: Services, actor: str, year: int, kind: Kind) -> None:
    """確定した年分のデータを作って保存する。今の版で保存済みなら、何もしない。"""
    with services.database.read() as connection:
        ctx = Context(connection, actor)
        require_finalized(ctx, year)
        event = reports.latest_event(connection, year)
        assert event is not None
        if reports.etax_status(ctx, year, kind).is_current:
            return
        procedure, path = ready(services.schema_dir, kind, year)
        made = make(reports.checked(ctx, year)[0], kind, procedure, path)
    if made.document is None:
        first = made.problems[0]
        raise unprocessable(
            first.code,
            "e-Tax のデータを作れません",
            [(f"/{p.field or ''}", f"{p.field or ''}：{p.message}") for p in made.problems],
        )
    with receive(io.BytesIO(made.document), made.file_name) as plain:
        received = replace(plain, media_type=MEDIA_TYPE)
        services.store.put(received.object_key, received.body)
        with services.database.write() as connection:
            now = reports.latest_event(connection, year)
            # 保存の間に確定を解除したか、同じものを保存し終えていたら、何もしない
            if now is None or now.id != event.id:
                return
            if reports.etax_status(Context(connection, actor), year, kind).is_current:
                return
            document_id = stored.insert(
                connection,
                schema.document,
                received,
                actor,
                kind="GENERATED",
                received_as="ELECTRONIC",
            )
            connection.execute(
                schema.generated_report.insert().values(
                    id=new_id(),
                    year=year,
                    document_id=document_id,
                    report=kind,
                    format="XTX",
                    closing_import_id=event.closing_import_id,
                    calculation_run_id=event.calculation_run_id,
                    procedure_version=made.procedure.version,
                    created_at=now_utc(),
                )
            )
