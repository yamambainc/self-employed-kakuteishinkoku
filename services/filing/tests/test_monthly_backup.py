"""毎月の自動のバックアップ。決算とは別に取る。"""

from conftest import Api


def test_only_filing_is_taken(empty: Api) -> None:
    assert empty.post("/backups/monthly")["state"] == "WAITING"
    empty.post("/filing-years", {"year": 2026})
    assert empty.post("/backups/monthly")["state"] == "DONE"
    [taken] = empty.get("/backups")["items"]
    assert [p.name for p in (empty.settings.backup_dir / taken["name"]).iterdir()] == ["filing"]
