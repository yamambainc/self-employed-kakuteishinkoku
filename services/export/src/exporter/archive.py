"""届いた材料から、ZIP を少しずつ作る。ZIP の全体は、メモリにもディスクにも置かない。"""

import hashlib
import io
import unicodedata
import zipfile
from collections.abc import Callable, Collection, Generator, Iterator, Mapping, Sequence
from datetime import datetime
from typing import IO

from export_contract import (
    FAILURE,
    INDEX,
    MANIFEST,
    PART,
    README,
    Excluded,
    Failure,
    Manifest,
    Part,
    Service,
)
from service_platform.clock import JST

from exporter import texts
from exporter.sources import Source

CHUNK = 1 << 20
# すでに圧縮されている種類
STORED = (".pdf", ".jpg", ".png", ".heic")
UNEXPECTED = "出力の途中で、サービスとの接続が切れました。もう一度出力してください"


class ExportFailed(Exception):
    def __init__(
        self, title: str, problems: Mapping[Service, Sequence[Excluded]] | None = None
    ) -> None:
        super().__init__("export_failed")
        self.title = title
        self.problems = dict(problems or {})


class _Output(io.RawIOBase):
    """zipfile が書いた分を、渡すまでためる。"""

    def __init__(self) -> None:
        self._waiting = bytearray()

    def writable(self) -> bool:
        return True

    def write(self, data: object) -> int:
        before = len(self._waiting)
        self._waiting += data  # type: ignore[arg-type]
        return len(self._waiting) - before

    def take(self) -> bytes:
        found = bytes(self._waiting)
        self._waiting.clear()
        return found


def build(
    sources: Mapping[Service, Source],
    allowed: Mapping[Service, Collection[str]],
    created_at: str,
    on_part: Callable[[Part], None],
) -> Iterator[bytes]:
    """ZIP の内容。途中で失敗したら例外にし、末尾の目次と manifest.json を書かない。"""
    output = _Output()
    parts: list[Part] = []
    used: set[str] = set()
    archive = zipfile.ZipFile(output, "w")
    try:
        for service, source in sources.items():
            part = yield from _copy(
                archive, output, source, allowed.get(service, ()), service, used
            )
            on_part(part)
            parts.append(part)
        contents = {README: texts.readme(created_at, parts), INDEX: texts.index(parts)}
        manifest = Manifest(
            created_at=created_at,
            parts=tuple(parts),
            texts={name: hashlib.sha256(body).hexdigest() for name, body in contents.items()},
        )
        # 復元では、これがあることを、最後まで書けた印にする
        contents[MANIFEST] = manifest.model_dump_json(indent=2).encode()
        for name, body in contents.items():
            with archive.open(_info(name, len(body), texts.local(created_at)), "w") as target:
                target.write(body)
            yield output.take()
        archive.close()
        yield output.take()
    except BaseException:
        # 途中で終わるときに、後片付けで目次を書かせない
        archive.fp = None
        raise


def _copy(
    archive: zipfile.ZipFile,
    output: _Output,
    source: Source,
    allowed: Collection[str],
    service: Service,
    used: set[str],
) -> Generator[bytes, None, Part]:
    """1 つのサービスの分を写し、最後に届いた一覧を返す。"""
    copied: dict[str, tuple[int, str]] = {}
    for member, content in source.open(allowed):
        if member.name == FAILURE:
            failure = Failure.model_validate_json(content.read())
            raise ExportFailed(failure.title, {service: failure.problems})
        if member.name == PART:
            part = Part.model_validate_json(content.read())
            if part.service != service or copied != {
                f.path: (f.byte_size, f.sha256) for f in part.files
            }:
                raise ExportFailed(UNEXPECTED)
            return part
        _check_path(member.name, used)
        digest = hashlib.sha256()
        info = _info(member.name, member.size, datetime.fromtimestamp(member.mtime, JST))
        with archive.open(info, "w") as target:
            for chunk in _chunks(content):
                digest.update(chunk)
                target.write(chunk)
                yield output.take()
        yield output.take()
        copied[member.name] = (member.size, digest.hexdigest())
    raise ExportFailed(UNEXPECTED)


def _info(name: str, size: int, at: datetime) -> zipfile.ZipInfo:
    """日本語の名前には、zipfile が UTF-8 の印を付ける。"""
    info = zipfile.ZipInfo(name, at.timetuple()[:6])
    info.compress_type = (
        zipfile.ZIP_STORED if name.lower().endswith(STORED) else zipfile.ZIP_DEFLATED
    )
    info.external_attr = 0o644 << 16
    # 先に決めておくと、小さいファイルに、4 GB を超えるときの形式を使わない
    info.file_size = size
    return info


def _chunks(content: IO[bytes]) -> Iterator[bytes]:
    while chunk := content.read(CHUNK):
        yield chunk


def _check_path(path: str, used: set[str]) -> None:
    """サービスの間でも、重なりと、展開する場所の外に出るパスが無いことを確かめる。"""
    key = unicodedata.normalize("NFKC", path).casefold()
    if key in used or any(part in ("", ".", "..") for part in path.split("/")) or "/" not in path:
        raise ExportFailed("ZIP の中のパスを決められませんでした")
    used.add(key)
