"""国税庁のスキーマから帳票の要素の並びを読み、できたファイルを検証する。

スキーマはリポジトリに含めない。呼び出す側が、取り込んだ場所を渡す。
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from pathlib import Path

from lxml import etree

XSD = "{http://www.w3.org/2001/XMLSchema}"


@dataclass(frozen=True)
class Node:
    """帳票の要素。children が空なら値を持つ欄。"""

    tag: str
    max_occurs: int | None
    children: tuple[Node, ...] = ()
    ref_targets: tuple[str, ...] = ()
    redefined: bool = False
    """帳票で型を定義し直した欄。値の子要素が、共通ではなく手続の名前空間になる。"""

    def tags(self) -> set[str]:
        return {self.tag}.union(*(child.tags() for child in self.children))


def _occurs(element: etree._Element) -> int | None:
    raw = element.get("maxOccurs", "1")
    return None if raw == "unbounded" else int(raw)


@cache
def load_form(schema_root: Path, namespace: str, form_id: str, version: int) -> Node:
    """帳票の要素の木を、スキーマの順で返す。"""
    path = schema_root / namespace / f"{form_id}-{version:03d}.xsd"
    root = etree.parse(path).getroot()
    types = {str(t.attrib["name"]): t for t in root.iterfind(f"{XSD}complexType")}

    def build(element: etree._Element) -> Node:
        tag = str(element.attrib["name"])
        type_name = element.get("type", "")
        if type_name.startswith("gen:") and type_name.endswith("ref"):
            return Node(tag, _occurs(element), (), (type_name[4:-3],))
        definition = element.find(f"{XSD}complexType")
        if definition is None:
            definition = types.get(type_name)
        if definition is None:
            return Node(tag, _occurs(element))
        targets = [
            str(e.attrib["value"])
            for a in definition.iterfind(f"{XSD}attribute[@name='IDREF']")
            for e in a.iter(f"{XSD}enumeration")
        ]
        if targets:
            return Node(tag, _occurs(element), (), tuple(targets))
        if definition.find(f"{XSD}complexContent/{XSD}restriction/{XSD}sequence") is not None:
            return Node(tag, _occurs(element), redefined=True)
        sequence = definition.find(f"{XSD}sequence")
        children = () if sequence is None else tuple(map(build, sequence.iterfind(f"{XSD}element")))
        return Node(tag, _occurs(element), children)

    form = root.find(f"{XSD}group/{XSD}sequence/{XSD}element[@name='{form_id}']")
    if form is None:
        raise ValueError(f"{path.name} に {form_id} の定義が無い")
    return build(form)


def validate(schema_root: Path, namespace: str, schema_file: str, document: bytes) -> None:
    """手続のスキーマで検証する。合わなければ DocumentInvalid。"""
    schema = etree.XMLSchema(etree.parse(schema_root / namespace / schema_file))
    schema.assertValid(etree.fromstring(document))
