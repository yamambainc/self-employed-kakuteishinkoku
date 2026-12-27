"""国税庁の公開している CAB ファイルから、要るスキーマだけを取り込む。"""

import hashlib
import os
import shutil
import subprocess
import tempfile
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO, Final

from filing.etax.procedures import Procedure, installed

URL: Final = "https://www.e-tax.nta.go.jp/shiyo/ksk2/download/e-taxall.CAB"
TIMEOUT_SECONDS = 60
# 公開されているファイルは約 126 MB。それより十分に大きいものは受け取らない
MAX_BYTES = 500 * 1024 * 1024


class InstallError(Exception):
    """取り込めない理由。取り込み済みのスキーマは変えていない。"""


@contextmanager
def download() -> Iterator[BinaryIO]:
    request = urllib.request.Request(URL)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            yield response
    except OSError as error:
        raise InstallError("国税庁のサイトからダウンロードできませんでした") from error


def install(
    root: Path,
    procedures: Iterable[Procedure],
    source: BinaryIO,
    extract: Callable[[Path, Path], None] | None = None,
) -> list[str]:
    """照合に通った手続のスキーマを置き、合わなかったファイルの名前を返す。"""
    with tempfile.TemporaryDirectory(dir=root, prefix=".install-") as name:
        work = Path(name)
        cab, files = work / "all.cab", work / "files"
        _copy(source, cab)
        files.mkdir()
        (extract or _cabextract)(cab, files)
        cab.unlink()
        # CAB の中のフォルダーの名前は日本語なので、最後の 2 段だけで見分ける
        found = {"/".join(p.parts[-2:]): p for p in files.rglob("*.xsd")}
        problems: list[str] = []
        for procedure in procedures:
            wrong = [
                path
                for path, sha256 in procedure.files.items()
                if path not in found or _sha256(found[path]) != sha256
            ]
            problems += wrong
            if not wrong:
                _place(root, work, procedure, found)
        return sorted(set(problems))


def _copy(source: BinaryIO, target: Path) -> None:
    size = 0
    with target.open("wb") as output:
        while chunk := source.read(1 << 20):
            size += len(chunk)
            if size > MAX_BYTES:
                raise InstallError("ファイルが大きすぎます")
            output.write(chunk)
    if size == 0:
        raise InstallError("ファイルの中身がありません")


def _cabextract(cab: Path, target: Path) -> None:
    command = ["cabextract", "-q", "-F", "*.xsd", "-d", str(target), str(cab)]
    try:
        # 出力には仕様書のファイルの名前が入るので、表示しない
        result = subprocess.run(command, capture_output=True, check=False)  # noqa: S603
    except FileNotFoundError as error:
        raise InstallError("cabextract がありません") from error
    if result.returncode != 0:
        raise InstallError(
            "CAB ファイルを開けませんでした。ファイルが壊れていないか確かめてください"
        )


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _place(root: Path, work: Path, procedure: Procedure, found: dict[str, Path]) -> None:
    """途中で止まっても半端なフォルダーが残らないように、名前の変更で置く。"""
    if installed(root, procedure):
        return
    staged = work / procedure.directory
    for path in procedure.files:
        target = staged / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(found[path], target)
    os.rename(staged, root / procedure.directory)
