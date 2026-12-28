"""Windows と macOS の標準の機能で開けることを確かめるための、架空の ZIP。

使い方: sample_zip.py make <ZIP> <合計の MB>、sample_zip.py check <ZIP> <展開したディレクトリ>
"""

import hashlib
import io
import sys
import tarfile
import unicodedata
import zipfile
from collections.abc import Collection, Iterator
from pathlib import Path
from typing import IO

from export_contract import PART, Check, File, Part, Paths
from exporter.archive import build

AT = "2026-12-04T15:30:00.000000Z"
NAMES = [
    "架空商店",
    "ガギグゲゴ・パピプペポ",
    "ガス（濁点を分けた名前）",
    'A/B\\C:D*E?F"G<H>I|J',
    "CON",
    "末尾の点と空白. ",
    "髙橋﨑①㈱",
    "𠮷野家😀",
    "ABC",
    "abc",
    "長い名前" * 30,
]


class Sample:
    def __init__(self, megabytes: int) -> None:
        paths = Paths()
        contents: list[tuple[str, bytes]] = []
        for i, name in enumerate(NAMES):
            directory = f"receipt/2026-12/{paths.directory(str(i), name)}"
            for _ in range(2):
                path = paths.file(directory, "2026-12-05_11000", ".pdf")
                contents.append((path, f"%PDF-1.7 {path}".encode()))
            contents.append((paths.file("other/books/日付なし", name, ".txt"), name.encode()))
        self.block = bytes(range(256)) * 78_125
        self.contents = contents
        self.blocks = [f"certificates/2026/{i:04}.pdf" for i in range(megabytes // 20)]

    def check(self) -> Check:
        raise NotImplementedError

    def open(self, allowed: Collection[str]) -> Iterator[tuple[tarfile.TarInfo, IO[bytes]]]:
        files = []
        for path, content in [*self.contents, *((p, self.block) for p in self.blocks)]:
            files.append(
                File(
                    key=path,
                    role="DOCUMENT",
                    path=path,
                    sha256=hashlib.sha256(content).hexdigest(),
                    byte_size=len(content),
                    created_at=AT,
                    label="領収書",
                )
            )
            yield _member(path, content)
        part = Part(service="books", created_at=AT, files=tuple(files), excluded=(), notes=())
        yield _member(PART, part.model_dump_json().encode())


def _member(name: str, content: bytes) -> tuple[tarfile.TarInfo, IO[bytes]]:
    info = tarfile.TarInfo(name)
    info.size = len(content)
    info.mtime = 1_796_398_200
    return info, io.BytesIO(content)


def make(target: Path, megabytes: int) -> None:
    with target.open("wb") as out:
        for chunk in build({"books": Sample(megabytes)}, {}, AT, lambda _: None):
            out.write(chunk)
    print(f"{target.stat().st_size:,} バイト")


def check(source: Path, directory: Path) -> int:
    """展開したファイルの名前と内容が、ZIP と同じか。"""
    found = {
        unicodedata.normalize("NFC", p.relative_to(directory).as_posix()): p
        for p in directory.rglob("*")
        if p.is_file()
    }
    with zipfile.ZipFile(source) as archive:
        names = set(archive.namelist())
        for name in sorted(names ^ set(found)):
            print(f"NG: {'展開されていない' if name in names else '名前が違う'}: {name}")
        for name in names & set(found):
            with archive.open(name) as a, found[name].open("rb") as b:
                if (
                    hashlib.file_digest(a, "sha256").digest()
                    != hashlib.file_digest(b, "sha256").digest()
                ):
                    print(f"NG: 内容が違う: {name}")
                    return 1
    if names != set(found):
        return 1
    print(f"OK: {len(names)} 件の名前と内容が同じ")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    match sys.argv[1:]:
        case ["make", target, megabytes]:
            make(Path(target), int(megabytes))
        case ["check", source, directory]:
            sys.exit(check(Path(source), Path(directory)))
        case _:
            sys.exit(__doc__)
