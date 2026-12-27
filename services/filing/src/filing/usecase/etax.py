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
from filing.etax.procedures import ClosingForm, Kind, Procedure
from filing.etax.schema import Node, find_violations, load_form, tax_offices
from filing.forms.definition import Cell, Rows
from filing.forms.definition import Form as Definition
from filing.forms.render import cell_value, used_pages
from filing.services import Services
from filing.store import schema
from filing.usecase import calculation, closings, consumption_tax, form_values, reports
from filing.usecase.context import Context
from filing.usecase.input_types import RefundAccount
from filing.usecase.years import get_year

SOFTWARE: Final = "self-employed-kakuteishinkoku"
MEDIA_TYPE: Final = "application/xml"
INSTALL_COMMAND: Final = "docker compose run --rm filing python -m filing.schemas install"
FILE_NAMES: Final[dict[Kind, str]] = {
    "income-tax": "所得税の申告",
    "consumption-tax": "消費税の申告",
}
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
class Source:
    """データにする 1 つの申告。所得税と消費税で、作り方が同じになるようにそろえたもの。"""

    year: int
    kind: Kind
    forms: tuple[Definition, ...]
    # 値の無い、必須の欄の名前
    missing: list[str]
    # 様式の定義が指す値
    values: dict[str, Any]
    given: calculation.Inputs
    is_refund: bool
    # 手続だけにある、共通の項目
    shared: dict[str, v.Scalar]
    # データに入れない項目と、値の違いの知らせ
    empty: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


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


def ready(
    root: Path, kind: Kind, year: int, closing_form: ClosingForm | None = None
) -> tuple[Procedure, Path]:
    """使う版の組と、取り込んだスキーマの場所。"""
    procedure = procedures.find(kind, year, today_jst(), closing_form)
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


def income_tax(calculated: calculation.Calculated) -> Source:
    prepared = [
        reports.build(calculated, name, "FINAL")
        for name in reports.names(calculated.closing.return_type)
    ]
    given = calculated.inputs
    person = given.taxpayer
    assert person is not None
    family = "、親族" if given.family else ""
    is_refund = bool(calculated.result.settlement.refundable)
    empty = [f"マイナンバー（本人{family}）"]
    if any(x.kind == "REAL_ESTATE" for x in given.other_incomes):
        # 帳簿の付け方の番号。このツールの外の帳簿なので分からない
        empty.append("第一表 収入 不動産の区分")
    return Source(
        year=calculated.year,
        kind="income-tax",
        forms=tuple(f for p in prepared for f in p.forms),
        missing=[
            *(name for p in prepared for name in p.rendered.missing),
            *form_values.missing_refund_account(given, is_refund=is_refund),
        ],
        values=form_values.build(calculated),
        given=given,
        is_refund=is_refund,
        shared={
            "ICHIGATSUIPPI_ADR": person.january_address or person.address,
            # 決算書の業種名の欄も、この項目を指す
            "SHOKUGYO": person.occupation or given.business.business_type,
            "BIRTHDAY": person.birth_date,
            "NENBUN": v.TaxYear(calculated.year),
        },
        empty=empty,
    )


def make(source: Source, procedure: Procedure, path: Path, created_on: date | None = None) -> Made:
    """データを作って検査する。問題があれば document を空にし、見つかったものをすべて返す。"""
    findings = _Findings(notes=list(source.notes))
    values = source.values
    it = _it(source, procedure, tax_offices(path), findings)
    findings.problems += [
        EtaxProblem(code="required_field_missing", field=name, message="値がありません")
        for name in source.missing
    ]
    labels = dict(_IT_LABELS)
    forms: list[Form] = []
    amounts: dict[cross_checks.Key, list[str]] = {}
    # 帳票の順は、手続のスキーマの順とする
    for form in sorted(source.forms, key=lambda f: list(procedure.forms).index(f.form)):
        if procedure.forms[form.form] != form.version:
            raise conflict("etax_not_supported", f"{form.title}の版が、e-Tax の版と合いません")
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
        created_on=created_on or today_jst(),
    )
    document = None
    if not findings.problems:
        document = _build(submission, path, procedure, labels, amounts, findings)
    return Made(
        document=None if findings.problems else document,
        file_name=file_name(source.year, source.kind),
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

    def row(self, cells: Any, values: Any, prefix: str) -> v.Values:
        found: v.Values = {}
        for cell in cells:
            value = cell_value(cell, values)
            if value is None:
                continue
            label = f"{prefix} {cell.label}"
            node = self.nodes[cell.tag]
            if len(node.ref_targets) > 1:
                target = _REFERENCES[cell.value or ""]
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


# 検査の結果、保存、取り出し


# 申告書と付表の組。スキーマは、付表が無くても通る
_SCHEDULES: Final = (
    {"SHA010", "SHB017", "SHB033"},
    {"SHA010", "SHB070"},
    {"SHA020", "SHB047", "SHB067"},
    {"SHA020", "SHB070"},
)


def consumption_tax_source(found: consumption_tax.Return) -> Source:
    consumption_tax.check_complete(found)
    period = found.values["period"]
    # 率の欄は、小数で書く
    values = {
        **found.values,
        "sheets": {
            sheet: {
                code: Decimal(x) if code.startswith("C") and isinstance(x, str) else x
                for code, x in cells.items()
            }
            for sheet, cells in found.values["sheets"].items()
        },
    }
    ids = {f.form for f in found.forms}
    if ids not in _SCHEDULES:
        raise unprocessable(
            "verification_failed", f"付表がそろっていません（{'、'.join(sorted(ids))}）"
        )
    notes = []
    if schedule := values["sheets"].get("SHB033"):
        # 様式では小数第 1 位まで、データでは第 2 位まで書く。どちらも切り捨てる
        taxable, whole = schedule.get("G44") or 0, schedule.get("G47") or 0
        ratio = Decimal(taxable * 10_000 // whole if whole else 0) / 100
        schedule["C01"] = ratio
        notes.append(f"課税売上割合には、小数第 2 位までの {ratio:.2f}% が入ります")
    notes += [
        f"{name}は、データに入れていません。別に作ってください（{reason}）"
        for name, reason in found.not_made
    ]
    return Source(
        year=found.year,
        kind="consumption-tax",
        forms=found.forms,
        missing=found.rendered.missing,
        values=values,
        given=found.given,
        is_refund=found.is_refund,
        shared={"KAZEI_KIKAN_FROM": period["start"], "KAZEI_KIKAN_TO": period["end"]},
        empty=["マイナンバー（本人）"],
        notes=notes,
    )


def _make(ctx: Context, root: Path, year: int, kind: Kind) -> Made:
    if kind == "income-tax":
        procedure, path = ready(root, kind, year)
        return make(income_tax(reports.checked(ctx, year)[0]), procedure, path)
    found = consumption_tax.load(ctx, year)
    procedure, path = ready(root, kind, year, found.closing_form)
    return make(consumption_tax_source(found), procedure, path)


def check(ctx: Context, root: Path, year: int, kind: Kind) -> EtaxCheck:
    made = _make(ctx, root, year, kind)
    return EtaxCheck(
        file_name=made.file_name,
        procedure_version=made.procedure.version,
        can_export=made.document is not None,
        problems=made.problems,
        empty_fields=made.empty_fields,
        notes=made.notes,
    )


def require_final(ctx: Context, year: int, kind: Kind, status: closings.Status | None) -> None:
    """保存と取り出しができる状態であること。status は、決算サービスとの照合の結果。"""
    if get_year(ctx, year).state == "FINALIZED":
        return
    if kind == "income-tax":
        raise conflict(
            "filing_not_finalized", f"{year} 年分の申告は確定していません。先に確定してください"
        )
    found = closings.active(ctx, year)
    if found is None or found[0].kind != "FINAL" or status not in closings.LATEST:
        raise conflict(
            "closing_not_final", "締めた最新の決算を取り込んでから、データを作ってください"
        )


def save(
    services: Services,
    actor: str,
    year: int,
    kind: Kind,
    status: closings.Status | None = None,
) -> None:
    """データを作って保存する。今の版と内容で保存済みなら、何もしない。"""
    with services.database.read() as connection:
        ctx = Context(connection, actor)
        require_final(ctx, year, kind, status)
        origin = reports.etax_origin(ctx, year, kind)
        if reports.etax_status(ctx, year, kind).is_current:
            return
        made = _make(ctx, services.schema_dir, year, kind)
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
            ctx = Context(connection, actor)
            # 保存の間に、確定を解除したか決算を取り込み直したら、保存しない
            if origin is None or reports.etax_origin(ctx, year, kind) != origin:
                return
            if reports.etax_status(ctx, year, kind).is_current:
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
                    closing_import_id=origin.closing_import_id,
                    calculation_run_id=origin.calculation_run_id,
                    procedure_version=made.procedure.version,
                    created_at=now_utc(),
                )
            )
