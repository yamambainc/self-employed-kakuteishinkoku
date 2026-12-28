"""ZIP の材料の出力。決算とは別に渡す。"""

from typing import Any

import pytest
from export_contract import Part

YEAR = "/filing-years/2026"
PENSION = {
    "type": "DEDUCTION",
    "kind": "SOCIAL_INSURANCE",
    "payee_name": "国民年金",
    "amount": 1000,
}
STATEMENTS = "financial_statements/2026"


def _export(api: Any) -> tuple[set[str], Part]:
    files, part = api.export()
    assert isinstance(part, Part)
    assert part.service == "filing"
    return set(files), part


def _upload(api: Any, name: str, kind: str, link: str | None = None) -> Any:
    data = {
        "kind": kind,
        "received_as": "ELECTRONIC",
        **({"filing_input_id": link} if link else {}),
    }
    content = f"%PDF-1.7 fictional {name}".encode()
    return api.call("POST", "/documents", files={"file": (name, content)}, data=data)


def test_only_finalized_reports_are_current(filled: Any) -> None:
    paths, part = _export(filled)
    assert paths == {"db-snapshot/latest/filing.sqlite"}
    assert part.notes == ("2026 年分は、申告を確定していないので、申告書の控えが入っていません。",)
    filled.post(f"{YEAR}/finalize", {"acknowledged": []})
    paths, part = _export(filled)
    reports = {p.removeprefix(STATEMENTS) for p in paths if p.startswith(STATEMENTS)}
    assert reports == {"/2026年分_青色申告決算書_控え.pdf", "/2026年分_確定申告書_控え.pdf"}
    assert part.notes == ("2026 年分は、所得税の .xtx を作っていないので、入っていません。",)
    filled.post(f"{YEAR}/unfinalize", {"reason": "直すため"})
    paths, _ = _export(filled)
    assert not [p for p in paths if p.startswith("financial_statements/")]
    assert len([p for p in paths if p.startswith(f"superseded/{STATEMENTS}/")]) == 2


def test_reports_that_were_not_saved_are_told(filled: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object) -> None:
        raise OSError

    monkeypatch.setattr("filing.usecase.reports.save", fail)
    filled.post(f"{YEAR}/finalize", {"acknowledged": []})
    monkeypatch.undo()
    _, part = _export(filled)
    for name in ("青色申告決算書", "確定申告書"):
        assert any(f"{name}の控えを保存できていない" in note for note in part.notes)
    filled.post(f"{YEAR}/reports", {})
    _, part = _export(filled)
    assert not any("控え" in note for note in part.notes)


def test_certificates_are_placed_by_year(api: Any) -> None:
    created = api.post(f"{YEAR}/filing-inputs", PENSION)["items"][0]
    _upload(api, "控除証明書.pdf", "CERTIFICATE", created["id"])
    _upload(api, "控除証明書.pdf", "CERTIFICATE")
    void = _upload(api, "メモ.pdf", "OTHER")
    api.post(f"/documents/{void['id']}/void", {"reason": "誤り"})
    paths, part = _export(api)
    assert paths - {"db-snapshot/latest/filing.sqlite"} == {
        "certificates/2026/控除証明書.pdf",
        "certificates/年分なし/控除証明書.pdf",
        "voided/other/filing/年分なし/メモ.pdf",
    }
    [linked] = [f for f in part.files if f.path.startswith("certificates/2026/")]
    assert linked.links == ("2026 年分の申告情報",)


def test_filing_is_exported_without_books(api: Any, books: Any) -> None:
    api.transport.is_down = True
    assert api.client.get("/internal/export").json()["service"] == "filing"
    paths, _ = _export(api)
    assert paths == {"db-snapshot/latest/filing.sqlite"}
