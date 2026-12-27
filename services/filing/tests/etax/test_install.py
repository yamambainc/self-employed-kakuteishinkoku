"""スキーマの取込と、版の組の選び方。"""

import hashlib
import io
import sys
from contextlib import nullcontext
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from filing import schemas
from filing.etax import install as module
from filing.etax import procedures
from filing.etax.install import InstallError, install
from filing.etax.procedures import Procedure

FILES = {"general/A.xsd": b"a", "shotoku/P1.xsd": b"p1", "shotoku/P2.xsd": b"p2"}


def _procedure(name: str, *paths: str, **changes: Any) -> Procedure:
    return Procedure.model_validate(
        {
            "id": name,
            "version": "1.0.0",
            "name": "架空の手続",
            "schema": paths[-1],
            "forms": {},
            "year_from": 2026,
            "year_to": 2026,
            "accepted_from": date(2027, 1, 4),
            "accepted_to": None,
            "files": {p: hashlib.sha256(FILES[p]).hexdigest() for p in paths},
            **changes,
        }
    )


FIRST = _procedure("P1", "general/A.xsd", "shotoku/P1.xsd")
SECOND = _procedure("P2", "general/A.xsd", "shotoku/P2.xsd")


def _extract(files: dict[str, bytes]) -> Any:
    """CAB を開く代わりに、公開元と同じ深さにファイルを置く。"""

    def run(cab: Path, target: Path) -> None:
        assert cab.read_bytes() == b"cab"
        for path, content in files.items():
            place = target / "19XMLスキーマ" / path
            place.parent.mkdir(parents=True, exist_ok=True)
            place.write_bytes(content)

    return run


def test_only_listed_files_are_installed(tmp_path: Path) -> None:
    files = {**FILES, "shotoku/OTHER.xsd": b"x"}
    assert install(tmp_path, [FIRST], io.BytesIO(b"cab"), _extract(files)) == []
    found = procedures.installed(tmp_path, FIRST)
    assert found is not None
    assert {str(p.relative_to(found)) for p in found.rglob("*.xsd")} == set(FIRST.files)
    # 途中のファイルを残さない
    assert [p.name for p in tmp_path.iterdir()] == [FIRST.directory]


@pytest.mark.parametrize("change", [{"shotoku/P2.xsd": b"changed"}, {"shotoku/P2.xsd": None}])
def test_procedure_with_a_wrong_file_is_not_installed(
    tmp_path: Path, change: dict[str, bytes | None]
) -> None:
    files = {k: v for k, v in {**FILES, **change}.items() if v is not None}
    wrong = install(tmp_path, [FIRST, SECOND], io.BytesIO(b"cab"), _extract(files))
    assert wrong == ["shotoku/P2.xsd"]
    assert procedures.installed(tmp_path, FIRST)
    assert procedures.installed(tmp_path, SECOND) is None


def test_changed_list_needs_another_install(tmp_path: Path) -> None:
    install(tmp_path, [FIRST], io.BytesIO(b"cab"), _extract(FILES))
    changed = _procedure("P1", "general/A.xsd", "shotoku/P2.xsd", "shotoku/P1.xsd")
    assert procedures.installed(tmp_path, changed) is None


def test_empty_source_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(InstallError):
        install(tmp_path, [FIRST], io.BytesIO(b""), _extract(FILES))
    assert list(tmp_path.iterdir()) == []


@pytest.fixture
def command(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(procedures, "load", lambda: {"income-tax": (FIRST,)})
    monkeypatch.setattr(module, "_cabextract", _extract(FILES))


def _no_download() -> Any:
    raise AssertionError("ダウンロードしない")


@pytest.mark.usefixtures("command")
def test_command_downloads_once(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert schemas.main(["install"], tmp_path, lambda: nullcontext(io.BytesIO(b"cab"))) == 0
    assert schemas.main(["install"], tmp_path, _no_download) == 0
    assert "取り込み済み" in capsys.readouterr().out


@pytest.mark.usefixtures("command")
def test_command_reads_a_given_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"cab")))
    assert schemas.main(["install", "--stdin"], tmp_path, _no_download) == 0
    assert procedures.installed(tmp_path, FIRST)


@pytest.mark.usefixtures("command")
def test_command_names_wrong_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(module, "_cabextract", _extract({"general/A.xsd": b"a"}))
    assert schemas.main(["install"], tmp_path, lambda: nullcontext(io.BytesIO(b"cab"))) == 1
    assert "shotoku/P1.xsd" in capsys.readouterr().err
    assert schemas.main(["unknown"], tmp_path, _no_download) == 2


def test_procedure_is_chosen_by_year_and_day(monkeypatch: pytest.MonkeyPatch) -> None:
    first = _procedure("P1", "shotoku/P1.xsd", accepted_to=date(2027, 5, 23))
    second = _procedure("P2", "shotoku/P2.xsd", accepted_from=date(2027, 5, 24))
    monkeypatch.setattr(procedures, "load", lambda: {"income-tax": (first, second)})

    def find(year: int, day: date) -> Procedure | None:
        return procedures.find("income-tax", year, day)

    # 受付の開始前は、最初の組を使う
    assert find(2026, date(2026, 12, 27)) == first
    assert find(2026, date(2027, 5, 23)) == first
    assert find(2026, date(2027, 5, 24)) == second
    assert find(2027, date(2028, 2, 1)) is None


def test_committed_lists_cover_the_forms() -> None:
    for items in procedures.load().values():
        for procedure in items:
            assert procedure.schema_path in procedure.files
            for form, version in procedure.forms.items():
                assert f"{procedure.namespace}/{form}-{version:03d}.xsd" in procedure.files
