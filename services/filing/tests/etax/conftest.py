"""e-Tax のデータのテストの用意。

国税庁のスキーマはリポジトリに無いので、様式の定義から同じ形の小さなスキーマを作る。
本物は、ETAX_SCHEMA_DIR に取り込んである環境だけで使う。
"""

import os
from datetime import date
from pathlib import Path

import pytest
from filing.etax import procedures
from filing.etax.procedures import Procedure
from filing.forms.definition import Cell, Rows, load

HEAD = """<xsd:schema xmlns:xsd="http://www.w3.org/2001/XMLSchema"
  xmlns:gen="http://xml.e-tax.nta.go.jp/XSD/general"
  targetNamespace="http://xml.e-tax.nta.go.jp/XSD/{}" elementFormDefault="qualified">"""
# 中身を確かめない、手続のスキーマ
ANY = """<xsd:element name="DATA"><xsd:complexType><xsd:sequence>
<xsd:any processContents="skip" maxOccurs="unbounded"/></xsd:sequence>
<xsd:attribute name="id"/></xsd:complexType></xsd:element></xsd:schema>"""
OFFICES = """<xsd:schema xmlns:xsd="http://www.w3.org/2001/XMLSchema"><xsd:annotation>
<xsd:documentation>
01001:架空国税局
01101:麹町
</xsd:documentation></xsd:annotation></xsd:schema>"""
TYPES = {
    "AMOUNT": "kingaku",
    "TEXT": "str",
    "CODE": "kubun",
    "NUMBER": "nonNegativeType",
    "RATE": "decimalType",
    "DATE": "yymmdd",
    "YEAR": "yy",
    "MONTH": "yymm",
    "DAY": "mmdd",
}
# 値の名前と、指す共通の項目
REFERENCES = {
    "person.tax_office": "ZEIMUSHO",
    "person.postal_code": "NOZEISHA_ZIP",
    "person.name": "NOZEISHA_NM",
    "person.name_kana": "NOZEISHA_NM_KN",
    "person.january_address": "ICHIGATSUIPPI_ADR",
    "person.birth_date": "BIRTHDAY",
    "person.occupation": "SHOKUGYO",
    "person.refund_account": "KANPU_KINYUKIKAN",
    "business.business_type": "SHOKUGYO",
    "business.trade_name": "NOZEISHA_YAGO",
    "business.accountant_name": "DAIRI_NM",
}
# 消費税の申告書で、指す先を選ぶ欄
CHOICES = {
    "person.name": "DAIHYO_NM NOZEISHA_NM",
    "person.name_kana": "DAIHYO_NM_KN NOZEISHA_NM_KN",
    "business.trade_name": "NOZEISHA_NM NOZEISHA_YAGO",
    "business.trade_name_kana": "NOZEISHA_NM_KN NOZEISHA_YAGO_KN",
}
# 番号を、区分ではなく数で書く欄
NUMBERS = {"flags.bookkeeping"}


def _type(cell: Cell) -> str:
    if target := REFERENCES.get(cell.value or ""):
        return f"{target}ref"
    if cell.tag == "ABA00090":
        return "NOZEISHA_ADRref"
    if cell.value in ("person.phone", "business.office_phone"):
        return "NOZEISHA_TELref" if cell.tag == "ABA00220" else "tel-number"
    return "nonNegativeType" if cell.value in NUMBERS else TYPES[cell.format]


def _element(cell: Cell, namespace: str) -> str:
    if namespace == "shohi" and cell.format in ("TEXT", "DATE"):
        return _heading(cell)
    return f'<xsd:element name="{cell.tag}" type="gen:{_type(cell)}"/>'


def _heading(cell: Cell) -> str:
    """消費税の書類の見出し。すべて、共通の項目を指す。"""
    value = cell.value or ""
    if value in CHOICES and not cell.tag.startswith(("D", "AY")):
        values = "".join(f'<xsd:enumeration value="{x}"/>' for x in CHOICES[value].split())
        return (
            f'<xsd:element name="{cell.tag}"><xsd:complexType><xsd:attribute name="IDREF">'
            f'<xsd:simpleType><xsd:restriction base="xsd:IDREF">{values}</xsd:restriction>'
            "</xsd:simpleType></xsd:attribute></xsd:complexType></xsd:element>"
        )
    more = {
        "person.address": "NOZEISHA_ADR",
        "person.phone": "NOZEISHA_TEL",
        "period.start": "KAZEI_KIKAN_FROM",
        "period.end": "KAZEI_KIKAN_TO",
    }
    return f'<xsd:element name="{cell.tag}" type="gen:{(REFERENCES | more)[value]}ref"/>'


def _sequence(name: str, inner: str, occurs: str) -> str:
    return (
        f'<xsd:element name="{name}" maxOccurs="{occurs}"><xsd:complexType><xsd:sequence>'
        f"{inner}</xsd:sequence></xsd:complexType></xsd:element>"
    )


def _write(root: Path, procedure: Procedure) -> None:
    space = procedure.namespace
    head = HEAD.replace("{}", space)
    (root / "general").mkdir(parents=True)
    (root / space).mkdir()
    (root / "general/zeimusho.xsd").write_text(OFFICES, encoding="utf8")
    (root / procedure.schema_path).write_text(head + ANY, encoding="utf8")
    for form in load():
        if form.form not in procedure.forms:
            continue
        pages = ""
        for number, page in enumerate(form.pages, start=1):
            inner = "".join(
                _sequence(i.tag, "".join(_element(c, space) for c in i.fields), str(i.max))
                if isinstance(i, Rows)
                else _element(i, space)
                for i in page.items
            )
            # ページに分かれていない帳票では、部の名前になる
            name = f"{form.form}-{number}" if len(form.pages) > 1 else f"{form.form[:2]}Z00000"
            pages += _sequence(name, inner, "1" if number == 1 else "unbounded")
        body = _sequence(form.form, pages, "1")
        path = root / space / f"{form.form}-{form.version:03d}.xsd"
        path.write_text(
            f'{head}<xsd:group name="g"><xsd:sequence>{body}</xsd:sequence></xsd:group>'
            "</xsd:schema>",
            encoding="utf8",
        )


@pytest.fixture
def procedure() -> Procedure:
    return procedures.load()["income-tax"][0]


@pytest.fixture
def install(procedure: Procedure, tmp_path: Path) -> Path:
    """小さなスキーマを、取り込んだ形で置いた場所。"""
    root = tmp_path / "etax-schema"
    for item in (procedure, *procedures.load()["consumption-tax"]):
        _write(root / item.directory, item)
    return root


@pytest.fixture(params=["definitions", "national"])
def schemas(request: pytest.FixtureRequest, procedure: Procedure, tmp_path: Path) -> Path:
    """小さなスキーマと、取り込んである環境では国税庁のスキーマ。"""
    if request.param == "definitions":
        _write(tmp_path / procedure.directory, procedure)
        return tmp_path / procedure.directory
    root = os.environ.get("ETAX_SCHEMA_DIR")
    found = procedures.installed(Path(root), procedure) if root else None
    if found is None:
        pytest.skip("国税庁のスキーマを取り込んでいない")
    return found


@pytest.fixture
def is_national(request: pytest.FixtureRequest) -> bool:
    return "national" in request.node.callspec.id


@pytest.fixture
def next_version(procedure: Procedure, monkeypatch: pytest.MonkeyPatch) -> Procedure:
    """受付の途中で版が変わった状態。"""
    later = procedure.model_copy(update={"version": "26.1.0", "accepted_from": date(2026, 1, 1)})
    monkeypatch.setattr(procedures, "load", lambda: {"income-tax": (later,), "consumption-tax": ()})
    return later
