"""国税庁のスキーマは使わず、同じ形の小さなスキーマで確かめる。"""

from datetime import date
from pathlib import Path

import pytest
from filing.etax import values as v
from filing.etax.builder import FieldError, Form, Submission, build, read_fields
from filing.etax.cross_checks import find_mismatches
from filing.etax.values import to_era
from lxml import etree

NS = "{http://xml.e-tax.nta.go.jp/XSD/demo}"
GEN = "{http://xml.e-tax.nta.go.jp/XSD/general}"

XSD = """<xsd:schema xmlns:xsd="http://www.w3.org/2001/XMLSchema"
  xmlns:gen="http://xml.e-tax.nta.go.jp/XSD/general">
<xsd:group name="g"><xsd:sequence><xsd:element name="F"><xsd:complexType><xsd:sequence>
  <xsd:element name="F-1" type="p1"/>
  <xsd:element name="F-2" type="p2" maxOccurs="unbounded"/>
</xsd:sequence></xsd:complexType></xsd:element></xsd:sequence></xsd:group>
<xsd:complexType name="p1"><xsd:sequence>
  <xsd:element name="YEAR" type="gen:NENBUNref"/>
  <xsd:element name="NAME" type="names"/>
  <xsd:element name="FIRST" type="gen:kingaku"/>
  <xsd:element name="GROUP"><xsd:complexType><xsd:sequence>
    <xsd:element name="SECOND" type="gen:kingaku"/>
  </xsd:sequence></xsd:complexType></xsd:element>
  <xsd:element name="ROW" maxOccurs="2"><xsd:complexType><xsd:sequence>
    <xsd:element name="ITEM" type="gen:str"/>
  </xsd:sequence></xsd:complexType></xsd:element>
  <xsd:element name="OWN" type="own"/>
  <xsd:element name="COMMON" type="gen:kubun"/>
</xsd:sequence></xsd:complexType>
<xsd:complexType name="p2"><xsd:sequence>
  <xsd:element name="YEAR2" type="gen:NENBUNref"/>
  <xsd:element name="THIRD" type="gen:kingaku"/>
  <xsd:element name="LINE" maxOccurs="2"><xsd:complexType><xsd:sequence>
    <xsd:element name="PART" type="gen:kingaku"/>
  </xsd:sequence></xsd:complexType></xsd:element>
</xsd:sequence></xsd:complexType>
<xsd:complexType name="names"><xsd:attribute name="IDREF"><xsd:simpleType>
  <xsd:restriction base="xsd:IDREF">
    <xsd:enumeration value="NOZEISHA_NM"/><xsd:enumeration value="NOZEISHA_YAGO"/>
  </xsd:restriction></xsd:simpleType></xsd:attribute></xsd:complexType>
<xsd:complexType name="own"><xsd:complexContent><xsd:restriction base="gen:kubun">
  <xsd:sequence><xsd:element name="kubun_CD"/></xsd:sequence>
</xsd:restriction></xsd:complexContent></xsd:complexType>
</xsd:schema>"""


@pytest.fixture
def schema_root(tmp_path: Path) -> Path:
    (tmp_path / "demo").mkdir()
    (tmp_path / "demo" / "F-001.xsd").write_text(XSD, encoding="utf-8")
    return tmp_path


def make(root: Path, form: v.Values, **it: v.Scalar) -> etree._Element:
    submission = Submission(
        namespace="demo",
        procedure_id="P",
        procedure_version="1.0.0",
        it={"NENBUN": v.TaxYear(2026), "NOZEISHA_NM": "架空　太郎", **it},
        forms=(Form("F", 1, form),),
        software="demo",
        created_on=date(2027, 1, 10),
    )
    return etree.fromstring(build(submission, root))


def test_elements_follow_schema_order_and_empty_ones_are_omitted(schema_root: Path) -> None:
    page = make(schema_root, {"SECOND": 2, "FIRST": 1}).find(f".//{NS}F-1")
    assert page is not None
    assert [etree.QName(e).localname for e in page.iter()] == [
        "F-1",
        "YEAR",
        "FIRST",
        "GROUP",
        "SECOND",
    ]


def test_page_without_values_is_not_created(schema_root: Path) -> None:
    assert make(schema_root, {"FIRST": 1}).find(f".//{NS}F-2") is None


def test_fixed_reference_is_added_automatically(schema_root: Path) -> None:
    root = make(schema_root, {"FIRST": 1})
    assert root.find(f".//{NS}YEAR").get("IDREF") == "NENBUN"
    # 行き先を選ぶ欄は、自動では作らない
    assert root.find(f".//{NS}NAME") is None


def test_reference_to_missing_it_item_is_rejected(schema_root: Path) -> None:
    with pytest.raises(ValueError, match="NOZEISHA_YAGO"):
        make(schema_root, {"NAME": v.Ref("NOZEISHA_YAGO")})


def test_children_use_the_namespace_of_the_defining_schema(schema_root: Path) -> None:
    root = make(schema_root, {"OWN": v.Code(1), "COMMON": v.Code(2)})
    assert root.find(f".//{NS}OWN/{NS}kubun_CD").text == "1"
    assert root.find(f".//{NS}COMMON/{GEN}kubun_CD").text == "2"


def test_unknown_tag_is_rejected(schema_root: Path) -> None:
    with pytest.raises(ValueError, match="TYPO"):
        make(schema_root, {"FIRST": 1, "TYPO": 1})


def test_too_many_rows_are_rejected(schema_root: Path) -> None:
    with pytest.raises(FieldError, match="2 行まで"):
        make(schema_root, {"ROW": [{"ITEM": "a"}] * 3})


def test_rows_continue_on_a_repeatable_page(schema_root: Path) -> None:
    root = make(schema_root, {"THIRD": 9, "LINE": [{"PART": i} for i in range(1, 6)]})
    pages = root.findall(f".//{NS}F-2")
    assert [p.get("page") for p in pages] == ["1", "2", "3"]
    assert [[e.text for e in p.iter(f"{NS}PART")] for p in pages] == [["1", "2"], ["3", "4"], ["5"]]
    # 年分などの参照は、どの枚にも書く。1 つだけの欄は、1 枚目に書く
    assert [len(p.findall(f"{NS}YEAR2")) for p in pages] == [1, 1, 1]
    assert [len(p.findall(f"{NS}THIRD")) for p in pages] == [1, 0, 0]
    fields = read_fields(etree.tostring(root))
    assert fields["F", "PART"] == ["1", "2", "3", "4", "5"]


def test_forbidden_character_names_the_field(schema_root: Path) -> None:
    with pytest.raises(FieldError, match="「①」") as error:
        make(schema_root, {"ROW": [{"ITEM": "架空①"}]})
    assert error.value.tag == "ITEM"


def test_catalog_points_to_every_form(schema_root: Path) -> None:
    root = make(schema_root, {"FIRST": 1})
    abouts = [e.get("about") for e in root.iter() if e.get("about")]
    ids = {e.get("id") for e in root.iter() if e.get("id")}
    assert abouts == ["#IT", "#F-1"]
    assert {a[1:] for a in abouts} <= ids


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(1989, 1, 7), (3, 64)),
        (date(1989, 1, 8), (4, 1)),
        (date(2019, 4, 30), (4, 31)),
        (date(2019, 5, 1), (5, 1)),
    ],
)
def test_era_boundaries(day: date, expected: tuple[int, int]) -> None:
    assert to_era(day) == expected


def test_cross_check_treats_missing_as_zero() -> None:
    pairs = {("A", "B"): {"x": "y"}, ("A", "C"): {"x": "z"}}
    assert find_mismatches({}, {"A", "B"}, pairs) == []
    fields = {("A", "x"): ["1"], ("C", "z"): ["2"]}
    # ファイルに入れていない帳票とは比べない
    assert find_mismatches(fields, {"A", "B"}, pairs) == [(("A", "x"), ("B", "y"))]
    # 足し引きした値とも比べる
    summed = {("A", "B"): {"x": "p-q"}}
    fields = {("A", "x"): ["-3"], ("B", "p"): ["2"], ("B", "q"): ["5"]}
    assert find_mismatches(fields, {"A", "B"}, summed) == []
