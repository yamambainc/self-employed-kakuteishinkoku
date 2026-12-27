"""国税庁のスキーマから帳票の要素の並びを読み、できたファイルを検証する。

スキーマはリポジトリに含めない。呼び出す側が、取り込んだ場所を渡す。
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from lxml import etree

XSD = "{http://www.w3.org/2001/XMLSchema}"


@dataclass(frozen=True)
class Node:
    """帳票の要素。children が空なら値を持つ欄。"""

    tag: str
    # 繰り返しの上限。None は無制限
    max_occurs: int | None
    children: tuple[Node, ...] = ()
    ref_targets: tuple[str, ...] = ()
    # 帳票で型を定義し直した欄。値の子要素が、共通ではなく手続の名前空間になる
    redefined: bool = False
    # もとになる共通の型の名前（kingaku、yymmdd など）
    base: str = ""

    def walk(self) -> Iterator[Node]:
        yield self
        for child in self.children:
            yield from child.walk()

    def tags(self) -> set[str]:
        return {node.tag for node in self.walk()}


def _occurs(element: etree._Element) -> int | None:
    raw = element.get("maxOccurs", "1")
    return None if raw == "unbounded" else int(raw)


@cache
def load_form(schema_root: Path, namespace: str, form_id: str, version: int) -> Node:
    """帳票の要素の木を、スキーマの順で返す。"""
    path = schema_root / namespace / f"{form_id}-{version:03d}.xsd"
    root = etree.parse(path).getroot()
    types = {
        str(t.attrib["name"]): t for t in root if t.tag in (f"{XSD}complexType", f"{XSD}simpleType")
    }

    def base_of(definition: etree._Element | None) -> str:
        """型の定義をたどり、共通の型の名前を返す。"""
        if definition is None:
            return ""
        for place in ("", f"{XSD}simpleContent/", f"{XSD}complexContent/"):
            for kind in ("extension", "restriction"):
                found = definition.find(f"{place}{XSD}{kind}")
                if found is not None:
                    name = found.get("base", "")
                    return name[4:] if name.startswith("gen:") else base_of(types.get(name))
        return ""

    def build(element: etree._Element) -> Node:
        tag = str(element.attrib["name"])
        occurs = _occurs(element)
        type_name = element.get("type", "")
        if type_name.startswith("gen:"):
            if type_name.endswith("ref"):
                return Node(tag, occurs, ref_targets=(type_name[4:-3],))
            return Node(tag, occurs, base=type_name[4:])
        definition = element.find(f"{XSD}complexType")
        if definition is None:
            definition = types.get(type_name)
        if definition is None:
            return Node(tag, occurs)
        targets = tuple(
            str(e.attrib["value"])
            for a in definition.iterfind(f"{XSD}attribute[@name='IDREF']")
            for e in a.iter(f"{XSD}enumeration")
        )
        if targets:
            return Node(tag, occurs, ref_targets=targets)
        if definition.find(f"{XSD}complexContent/{XSD}restriction/{XSD}sequence") is not None:
            return Node(tag, occurs, redefined=True, base=base_of(definition))
        sequence = definition.find(f"{XSD}sequence")
        if sequence is None:
            return Node(tag, occurs, base=base_of(definition))
        return Node(tag, occurs, tuple(map(build, sequence.iterfind(f"{XSD}element"))))

    form = root.find(f"{XSD}group/{XSD}sequence/{XSD}element[@name='{form_id}']")
    if form is None:
        raise ValueError(f"{path.name} に {form_id} の定義が無い")
    return build(form)


_OFFICE = re.compile(r"^\s*(\d{5})\s*[:：]\s*(\S+)\s*$", re.M)


@cache
def tax_offices(schema_root: Path) -> dict[str, str]:
    """税務署の名前から番号を引く表。スキーマの説明の一覧から作る。"""
    root = etree.parse(schema_root / "general" / "zeimusho.xsd").getroot()
    texts = ("".join(map(str, e.itertext())) for e in root.iter(f"{XSD}documentation"))
    found = [m.groups() for text in texts for m in _OFFICE.finditer(text)]
    # 下 3 桁が 100 までの番号は、国税局や審判所
    return {name: code for code, name in found if int(code[2:]) > 100}


@dataclass(frozen=True)
class Violation:
    """スキーマに合わない場所。tag は、値を持つ欄の名前。"""

    tag: str
    reason: str


_LIMIT = re.compile(r"maximum length of '(\d+)'")


@cache
def _validator(path: Path) -> etree.XMLSchema:
    return etree.XMLSchema(etree.parse(path))


def find_violations(schema_root: Path, schema: str, document: bytes) -> list[Violation]:
    """手続のスキーマで検証する。値は、応答やログに出さないように、理由に入れない。"""
    root = etree.fromstring(document)
    validator = _validator(schema_root / schema)
    if validator.validate(root):
        return []
    found: dict[Violation, None] = {}
    errors: Any = validator.error_log
    for error in errors:
        places = root.xpath(error.path) if error.path else []
        place = places[0] if isinstance(places, list) and places else None
        limit = _LIMIT.search(error.message)
        reason = (
            f"{limit[1]} 文字までにしてください"
            if error.type_name == "SCHEMAV_CVC_MAXLENGTH_VALID" and limit
            else "e-Tax で使えない値です"
        )
        tag = _field_of(place) if isinstance(place, etree._Element) else ""
        found.setdefault(Violation(tag, reason))
    # 同じ欄に、長さと型の 2 つの誤りが出るので、詳しい方だけを残す
    detailed = {v.tag for v in found if v.reason != "e-Tax で使えない値です"}
    return [v for v in found if v.tag not in detailed or v.reason != "e-Tax で使えない値です"]


def _field_of(element: etree._Element) -> str:
    """値の子要素（kubun_CD など）なら、それを持つ欄の名前。"""
    name = etree.QName(element).localname
    parent = element.getparent()
    return _field_of(parent) if name[0].islower() and parent is not None else name
