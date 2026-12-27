"""`.xtx` を組み立てる。CATALOG、IT、帳票の順に入れる。"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from lxml import etree

from filing.etax import values as v
from filing.etax.characters import check_text
from filing.etax.schema import Node, load_form

BASE = "http://xml.e-tax.nta.go.jp/XSD/"
GEN = BASE + "general"
RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
IT_VERSION = "1.5"

# IT 部の要素の順。使う項目だけを並べる。
IT_ORDER = (
    "ZEIMUSHO",
    "TEISYUTSU_DAY",
    "NOZEISHA_ID",
    "NOZEISHA_NM_KN",
    "NOZEISHA_NM",
    "NOZEISHA_ZIP",
    "NOZEISHA_ADR",
    "ICHIGATSUIPPI_ADR",
    "NOZEISHA_YAGO_KN",
    "NOZEISHA_YAGO",
    "NOZEISHA_TEL",
    "BIRTHDAY",
    "SHOKUGYO",
    "KANPU_KINYUKIKAN",
    "TETSUZUKI",
    "NENBUN",
    "KAZEI_KIKAN_FROM",
    "KAZEI_KIKAN_TO",
    "SHINKOKU_KBN",
)

IT_REDEFINED = {"TETSUZUKI", "SHINKOKU_KBN"}


@dataclass(frozen=True)
class Form:
    form_id: str
    version: int
    values: v.Values


@dataclass(frozen=True)
class Submission:
    """1 つのファイル。1 つの手続だけを入れる。"""

    namespace: str
    procedure_id: str
    procedure_version: str
    it: Mapping[str, v.Scalar]
    forms: tuple[Form, ...]
    software: str
    created_on: date


def _parts(value: v.Scalar) -> list[tuple[str, str, dict[str, str]]]:
    """子要素に分かれる値を、(名前, 文字, 属性) の並びにする。"""
    pairs: list[tuple[str, str | int]]
    match value:
        case date():
            era, year = v.to_era(value)
            pairs = [("era", era), ("yy", year), ("mm", value.month), ("dd", value.day)]
        case v.TaxYear():
            era, year = v.to_era(date(value.year, 12, 31))
            pairs = [("era", era), ("yy", year)]
        case v.YearMonth():
            # 改元の月は、月末の元号とする
            era, year = v.to_era(date(value.year, value.month, 28))
            pairs = [("era", era), ("yy", year), ("mm", value.month)]
        case v.MonthDay():
            pairs = [("mm", value.month), ("dd", value.day)]
        case v.Code():
            pairs = [("kubun_CD", value.code)]
            if value.name:
                pairs.append(("kubun_NM", value.name))
        case v.TaxOffice():
            pairs = [("zeimusho_CD", value.code), ("zeimusho_NM", value.name)]
        case v.Procedure():
            pairs = [("procedure_CD", value.code), ("procedure_NM", value.name)]
        case v.ZipCode():
            pairs = [("zip1", value.first), ("zip2", value.last)]
        case v.Phone():
            pairs = [("tel1", value.area), ("tel2", value.local), ("tel3", value.number)]
        case v.BankAccount():
            return [
                ("kinyukikan_NM", value.bank, {"kinyukikan_KB": value.bank_kind}),
                ("shiten_NM", value.branch, {"shiten_KB": value.branch_kind}),
                ("yokin", str(value.kind), {}),
                ("koza", value.number, {}),
            ]
        case _:
            return []
    return [(name, str(text), {}) for name, text in pairs]


def _fill(element: etree._Element, value: v.Scalar, child_namespace: str = GEN) -> None:
    tag = etree.QName(element).localname
    if isinstance(value, v.Ref):
        element.set("IDREF", value.target)
    elif isinstance(value, (bool, float)):
        raise TypeError(f"{tag}: {type(value).__name__} は使えない")
    elif isinstance(value, (str, int, Decimal)):
        element.text = check_text(tag, str(value))
    else:
        for name, text, attributes in _parts(value):
            child = etree.SubElement(element, f"{{{child_namespace}}}{name}", attributes)
            child.text = check_text(tag, text)


def _emit(
    parent: etree._Element, node: Node, values: v.Values, it_ids: Iterable[str], used: set[str]
) -> None:
    """値のある要素だけを、スキーマの順に作る。IT への参照は、行き先があれば自動で作る。"""
    namespace = etree.QName(parent).namespace
    qname = f"{{{namespace}}}{node.tag}"
    value = values.get(node.tag)
    if value is not None:
        used.add(node.tag)
    if isinstance(value, list):
        if node.max_occurs is not None and len(value) > node.max_occurs:
            raise ValueError(f"{node.tag}: {len(value)} 行は多すぎる（最大 {node.max_occurs}）")
        for row in value:
            element = etree.SubElement(parent, qname)
            row_used: set[str] = set()
            for child in node.children:
                _emit(element, child, row, it_ids, row_used)
            _reject_unknown(row, row_used)
        return
    if node.children:
        if value is not None:
            raise ValueError(f"{node.tag}: 子要素のある要素に値は書けない")
        element = etree.SubElement(parent, qname)
        for child in node.children:
            _emit(element, child, values, it_ids, used)
        if len(element) == 0:
            parent.remove(element)
        return
    if value is None and len(node.ref_targets) == 1 and node.ref_targets[0] in it_ids:
        value = v.Ref(node.ref_targets[0])
    if value is None:
        return
    if isinstance(value, v.Ref):
        if value.target not in node.ref_targets:
            raise ValueError(f"{node.tag}: {value.target} は参照できない")
        if value.target not in it_ids:
            raise ValueError(f"{node.tag}: IT に {value.target} が無い")
    elif node.ref_targets:
        raise ValueError(f"{node.tag}: 参照の欄に値は書けない")
    _fill(etree.SubElement(parent, qname), value, namespace if node.redefined else GEN)


def _reject_unknown(values: v.Values, used: set[str]) -> None:
    if unknown := sorted(set(values) - used):
        raise ValueError(f"帳票に無い、または使われなかった欄: {', '.join(unknown)}")


def _build_form(
    contents: etree._Element,
    form: Form,
    tree: Node,
    it_ids: Iterable[str],
    attributes: dict[str, str],
) -> str:
    element_id = f"{form.form_id}-1"
    root = etree.SubElement(
        contents,
        f"{{{etree.QName(contents).namespace}}}{form.form_id}",
        {"VR": f"{form.version}.0", "id": element_id, "page": "1", **attributes},
    )
    used: set[str] = set()
    for child in tree.children:
        is_page = child.tag.startswith(f"{form.form_id}-")
        # 参照だけのページは作らない
        if is_page and not child.tags() & form.values.keys():
            continue
        _emit(root, child, form.values, it_ids, used)
        if is_page:
            root[-1].set("page", "1")
    _reject_unknown(form.values, used)
    return element_id


def _build_catalog(catalog: etree._Element, form_ids: list[str]) -> None:
    namespace = etree.QName(catalog).namespace

    def own(parent: etree._Element, name: str) -> etree._Element:
        return etree.SubElement(parent, f"{{{namespace}}}{name}")

    def describe(parent: etree._Element, attribute: str, value: str) -> etree._Element:
        return etree.SubElement(parent, f"{{{RDF}}}description", {attribute: value})

    rdf = etree.SubElement(catalog, f"{{{RDF}}}RDF", nsmap={"rdf": RDF})
    report = describe(rdf, "id", "REPORT")
    own(report, "SEND_DATA")
    describe(own(report, "IT_SEC"), "about", "#IT")
    sequence = etree.SubElement(own(report, "FORM_SEC"), f"{{{RDF}}}Seq")
    for form_id in form_ids:
        describe(etree.SubElement(sequence, f"{{{RDF}}}li"), "about", f"#{form_id}")
    for name in (
        "TENPU_SEC",
        "XBRL_SEC",
        "XBRL2_1_SEC",
        "SOFUSHO_SEC",
        "ATTACH_SEC",
        "CSV_SEC",
    ):
        own(report, name)


def build(
    submission: Submission,
    schema_root: Path,
    load: Callable[[Path, str, str, int], Node] = load_form,
) -> bytes:
    namespace = BASE + submission.namespace
    nsmap: Any = {
        None: namespace,
        "gen": GEN,
        "kyo": BASE + "kyotsu",
        "xlink": "http://www.w3.org/1999/xlink",
        "xsi": "http://www.w3.org/2001/XMLSchema-instance",
    }
    data = etree.Element(f"{{{namespace}}}DATA", {"id": "DATA"}, nsmap=nsmap)
    procedure = etree.SubElement(
        data,
        f"{{{namespace}}}{submission.procedure_id}",
        {"VR": submission.procedure_version, "id": submission.procedure_id},
    )
    catalog = etree.SubElement(procedure, f"{{{namespace}}}CATALOG", {"id": "CATALOG"})
    contents = etree.SubElement(procedure, f"{{{namespace}}}CONTENTS", {"id": "CONTENTS"})
    it = etree.SubElement(contents, f"{{{namespace}}}IT", {"VR": IT_VERSION, "id": "IT"})
    if unknown := set(submission.it) - set(IT_ORDER):
        raise ValueError(f"IT に入れられない項目: {', '.join(sorted(unknown))}")
    for name in IT_ORDER:
        if name in submission.it:
            element = etree.SubElement(it, f"{{{namespace}}}{name}", {"ID": name})
            # 手続のスキーマで型を定義し直している項目だけ、子要素も手続の名前空間になる
            _fill(element, submission.it[name], namespace if name in IT_REDEFINED else GEN)

    attributes = {
        "softNM": submission.software,
        "sakuseiNM": "",
        "sakuseiDay": submission.created_on.isoformat(),
    }
    form_ids = [
        _build_form(
            contents,
            form,
            load(schema_root, submission.namespace, form.form_id, form.version),
            submission.it.keys(),
            attributes,
        )
        for form in submission.forms
    ]
    _build_catalog(catalog, form_ids)
    declaration = b'<?xml version="1.0" encoding="UTF-8"?>\n'
    return declaration + etree.tostring(data, encoding="UTF-8", xml_declaration=False)
