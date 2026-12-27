"""内容とバイト列の変換。"""

import hashlib
import json
from typing import Any

from closing_contract.model import VERSION, ClosingContent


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
    """保存したバイト列を、最新の版の内容にする。"""
    data: dict[str, Any] = json.loads(raw)
    major, _, minor = str(data.get("contract_version", "")).partition(".")
    latest_major, _, latest_minor = VERSION.partition(".")
    if major != latest_major or not minor.isdigit() or int(minor) > int(latest_minor):
        raise UnsupportedVersionError(f"版 {data.get('contract_version')} の決算は読めません")
    return ClosingContent.model_validate(data)
