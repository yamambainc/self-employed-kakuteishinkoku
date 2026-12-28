"""受け取ったファイルの検査と、保管するための準備。"""

import hashlib
import re
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import IO, BinaryIO

from service_platform.problems import Problem, unprocessable

MAX_BYTES = 20 * 1024 * 1024
HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}
MAIL_HEADER = re.compile(
    r"\A(?:[A-Za-z][A-Za-z0-9-]*:[^\r\n]*\r?\n(?:[ \t][^\r\n]*\r?\n)*){3}", re.ASCII
)
MAIL_FIELDS = re.compile(r"^(?:from|date|message-id|received|mime-version):", re.I | re.M)
# 種類ごとの拡張子。detect が返すものすべて
EXTENSIONS = {
    "application/pdf": ".pdf",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/heic": ".heic",
    "message/rfc822": ".eml",
    "text/csv": ".csv",
    "text/plain": ".txt",
}
INLINE_TYPES = ("application/pdf", "image/jpeg", "image/png")


@dataclass(frozen=True)
class Received:
    """一時ファイルに置いた、受け取ったファイル。"""

    body: IO[bytes]
    file_name: str
    sha256: str
    byte_size: int
    media_type: str

    @property
    def object_key(self) -> str:
        return f"documents/{self.sha256[:2]}/{self.sha256}"

    def content(self) -> bytes:
        self.body.seek(0)
        return self.body.read()


@contextmanager
def receive(source: BinaryIO, file_name: str | None) -> Iterator[Received]:
    digest = hashlib.sha256()
    size = 0
    with tempfile.TemporaryFile() as target:
        while chunk := source.read(1 << 20):
            size += len(chunk)
            if size > MAX_BYTES:
                raise Problem(413, "file_too_large", "ファイルが 20 MB を超えています")
            digest.update(chunk)
            target.write(chunk)
        if size == 0:
            raise unprocessable("empty_file", "ファイルの中身がありません")
        name = _clean_name(file_name)
        target.seek(0)
        media_type = detect(target.read(), name)
        yield Received(target, name, digest.hexdigest(), size, media_type)


def _clean_name(name: str | None) -> str:
    base = re.split(r"[\\/]", name or "")[-1]
    return re.sub(r"[\x00-\x1f\x7f]", "", base).strip()[:255] or "無題"


def detect(content: bytes, file_name: str) -> str:
    """内容から種類を決める。拡張子は、テキストの中の CSV を見分けるときだけ使う。"""
    if b"%PDF-" in content[:1024]:
        return "application/pdf"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content[4:8] == b"ftyp" and content[8:12] in HEIF_BRANDS:
        return "image/heic"
    text = _as_text(content)
    if text is None:
        raise unprocessable("unsupported_file_type", "対応していない種類のファイルです")
    if MAIL_HEADER.match(text) and MAIL_FIELDS.search(text):
        return "message/rfc822"
    return "text/csv" if file_name.lower().endswith(".csv") else "text/plain"


def _as_text(content: bytes) -> str | None:
    for encoding in ("utf-8-sig", "cp932", "iso2022_jp"):
        try:
            text = content.decode(encoding)
        except UnicodeDecodeError:
            continue
        # ESC は iso-2022-jp のメールに現れる
        if re.search(r"[\x00-\x08\x0e-\x1a\x1c-\x1f]", text):
            return None
        return text
    return None
