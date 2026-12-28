"""ZIP の最後に入れる、復元のための一覧。"""

from export_contract.model import Model, Part

MANIFEST = "manifest.json"
README = "README.txt"
INDEX = "index.csv"
# 書式を変えたら番号を上げ、前の番号も読めるままにする
FORMAT = 3
READABLE_FORMATS = (1, 2, 3)


class Manifest(Model):
    format: int = FORMAT
    # 出力を始めた日時。UTC
    created_at: str
    parts: tuple[Part, ...]
    # README.txt と index.csv の SHA-256
    texts: dict[str, str]
