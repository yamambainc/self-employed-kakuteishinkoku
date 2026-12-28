"""内容とバイト列の変換。"""

import hashlib
import json
from typing import Any, Final

from closing_contract.model import VERSION, ClosingContent

# 今の形に直せる、古い主番号ごとの最後の副番号
_OLD_MINORS: Final = {"1": 1}


class UnsupportedVersionError(ValueError):
    """読めない版の決算。決算を締め直すと、最新の版で作り直せる。"""


def encode(content: ClosingContent) -> bytes:
    """同じ内容なら、いつも同じバイト列にする。"""
    return json.dumps(
        content.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def decode(raw: bytes) -> ClosingContent:
    """保存したバイト列を、最新の版の形にする。古い版の内容は変換する。"""
    data: dict[str, Any] = json.loads(raw)
    major, _, minor = str(data.get("contract_version", "")).partition(".")
    latest_major, _, latest_minor = VERSION.partition(".")
    minors = {**_OLD_MINORS, latest_major: int(latest_minor)}
    if major not in minors or not minor.isdigit() or int(minor) > minors[major]:
        raise UnsupportedVersionError(f"版 {data.get('contract_version')} の決算は読めません")
    if major == "1":
        data["consumption_tax"] = _from_v1(data["consumption_tax"])
    return ClosingContent.model_validate(data)


def _from_v1(tax: dict[str, Any]) -> dict[str, Any]:
    """1.x の消費税の項目。

    1.x は計算の結果でなく、申告書に書く値を持つ。値の意味は受け取る側だけが知っているので、
    計算の結果には直さず、そのまま渡す。1.0 には、計算の項目が無い。
    """
    methods = {"GENERAL": "STANDARD", "SIMPLIFIED": "SIMPLIFIED", None: None}
    kept = {name: value for name, value in tax.items() if name not in ("form", "values")}
    return {
        "special_code": None,
        "annual_amount": None,
        "balance_amount": None,
        **kept,
        "method": methods[tax.get("form")],
        "result": None,
        "v1_values": tax.get("values", {}),
    }
