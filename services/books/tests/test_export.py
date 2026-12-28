"""ZIP の材料の出力。"""

import csv
import hashlib
import io
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from books.app import create_app
from books.settings import Settings
from conftest import Api, MemoryStore
from export_contract import Failure, Part
from fastapi.testclient import TestClient

INTERNAL = "/internal/export"


def _pdf(text: str) -> bytes:
    return f"%PDF-1.7 fictional {text}".encode()


def _receipt(api: Api, text: str, partner: str, **extra: Any) -> str:
    fields = {"transaction_date": "2026-12-05", "amount": 11000, "partner_id": partner}
    found: str = api.document(_pdf(text), **fields, **extra)["id"]
    return found


def _partner(api: Api, name: str) -> str:
    found: str = api.post("/partners", {"name": name})["id"]
    return found


def _part(api: Api, *allowed: str) -> tuple[dict[str, bytes], Part]:
    files, part = api.export(*allowed)
    assert isinstance(part, Part)
    assert set(files) == {f.path for f in part.files}
    for file in part.files:
        assert hashlib.sha256(files[file.path]).hexdigest() == file.sha256
        assert len(files[file.path]) == file.byte_size
    return files, part


def test_documents_are_placed_by_kind_month_and_partner(api: Api, tmp_path: Path) -> None:
    shop = _partner(api, "架空/商店")
    same = _partner(api, "架空／商店")
    first = _receipt(api, "a", shop)
    _receipt(api, "b", shop, received_as="PAPER_COPY")
    _receipt(api, "c", same)
    _receipt(api, "d", shop, kind="INVOICE_ISSUED")
    api.document(_pdf("e"), kind="OTHER", file_name="メモ.pdf")
    api.entry("supplies", "cash", 11000, "2026-12-05", description="文具", document_ids=[first])
    files, part = _part(api)
    assert {name: files[name] for name in files if not name.startswith("db-")} == {
        "receipt/2026-12/架空／商店/2026-12-05_11000.pdf": _pdf("a"),
        "receipt/2026-12/架空／商店/2026-12-05_11000_2.pdf": _pdf("b"),
        "receipt/2026-12/架空／商店_2/2026-12-05_11000.pdf": _pdf("c"),
        "invoice-issued/2026-12/架空／商店/2026-12-05_11000.pdf": _pdf("d"),
        "other/books/日付なし/メモ.pdf": _pdf("e"),
    }
    by_key = {f.key: f for f in part.files}
    assert by_key[first].links == ("2026-12-05 仕訳 1 文具",)
    assert by_key[first].counterparty == "架空/商店"
    assert [f.is_paper_copy for f in part.files].count(True) == 1
    copy = tmp_path / "copy.sqlite"
    copy.write_bytes(files["db-snapshot/latest/books.sqlite"])
    with sqlite3.connect(copy) as connection:
        assert connection.execute("SELECT count(*) FROM document").fetchone() == (5,)


def test_registered_again_after_voiding_appears_in_both(api: Api) -> None:
    shop = _partner(api, "架空商店")
    wrong = _receipt(api, "a", shop)
    api.post(f"/documents/{wrong}/void", {"reason": "日付の誤り"})
    _receipt(api, "a", shop)
    files, part = _part(api)
    name = "receipt/2026-12/架空商店/2026-12-05_11000.pdf"
    assert files[name] == files[f"voided/{name}"] == _pdf("a")
    assert {f.path: f.void_reason for f in part.files if f.role == "DOCUMENT"} == {
        name: None,
        f"voided/{name}": "日付の誤り",
    }


def test_statements_and_ledgers(api: Api, source: Any, april: bytes) -> None:
    api.upload(april)
    files, part = _part(api)
    [statement] = [n for n in files if n.startswith("statements/")]
    assert statement == "statements/事業用口座/2026-04-01_2026-04-30.csv"
    assert files[statement] == april
    assert part.notes == ("2026 年分は、決算を締めていないので、帳簿が入っていません。",)


def test_ledgers_of_the_current_closing_are_apart_from_old_ones(api: Api) -> None:
    api.entry("ordinary_deposit", "sales", 3_000_000, "2026-04-10")
    api.answer_all()
    api.close()
    api.post("/fiscal-years/2026/reopen", {"reason": "直すため"})
    files, part = _part(api)
    old = "superseded/ledgers/2026/revision-1/2026年分_仕訳帳.pdf"
    assert old in files
    assert not [n for n in files if n.startswith("ledgers/")]
    api.close()
    files, part = _part(api)
    assert len([n for n in files if n.startswith("ledgers/2026/")]) == 8
    assert {old, "ledgers/2026/2026年分_仕訳帳.csv"} <= set(files)
    assert part.notes == ()


def test_monthly_database_is_included(api: Api) -> None:
    api.post("/backups/monthly")
    api.entry("supplies", "cash", 100, "2026-04-10")
    files, part = _part(api)
    [monthly] = [f for f in part.files if f.role == "MONTHLY"]
    assert monthly.path == f"db-snapshot/{monthly.key[:4]}-{monthly.key[4:6]}/books.sqlite"
    path = api.settings.backup_dir / monthly.key / "books" / "database.sqlite"
    assert files[monthly.path] == path.read_bytes()
    assert api.client.get(INTERNAL).json()["file_count"] == 2
    path.write_bytes(b"x")
    _, failed = api.export()
    assert isinstance(failed, Failure)
    assert [(p.file.key, p.reason) for p in failed.problems] == [(monthly.key, "DAMAGED")]
    path.unlink()
    [problem] = api.client.get(INTERNAL).json()["problems"]
    assert (problem["file"]["key"], problem["reason"]) == (monthly.key, "MISSING")


def test_broken_documents_are_told_together_and_can_be_left_out(
    api: Api, store: MemoryStore
) -> None:
    shop = _partner(api, "架空商店")
    ids = [_receipt(api, text, shop) for text in "abc"]
    keys = [f"documents/{h[:2]}/{h}" for h in (hashlib.sha256(_pdf(t)).hexdigest() for t in "abc")]
    del store.objects[keys[0]]
    store.objects[keys[1]] += b"x"
    # 無いことは、写す前に分かる
    checked = api.client.get(INTERNAL).json()
    assert [(p["file"]["key"], p["reason"]) for p in checked["problems"]] == [(ids[0], "MISSING")]
    _, failed = api.export(ids[0])
    assert isinstance(failed, Failure)
    assert [p.file.key for p in failed.problems] == [ids[1]]
    _, failed = api.export()
    assert isinstance(failed, Failure)
    assert [(p.file.key, p.reason) for p in failed.problems] == [
        (ids[0], "MISSING"),
        (ids[1], "DAMAGED"),
    ]
    # 除いてよいとしたものでも、壊れていなければ入れる
    _, part = _part(api, *ids)
    assert [f.key for f in part.files if f.role == "DOCUMENT"] == [ids[2]]
    assert [p.file.key for p in part.excluded] == ids[:2]


def test_stopped_store_is_told_at_the_end(api: Api, store: MemoryStore) -> None:
    _receipt(api, "a", _partner(api, "架空商店"))
    store.is_down = True
    assert api.client.get(INTERNAL).json()["code"] == "object_store_unavailable"
    _, failed = api.export()
    assert failed == Failure(title="証憑の保管場所に接続できません")


def test_copies_are_not_left(api: Api, settings: Settings, store: MemoryStore) -> None:
    before = {p.name for p in settings.database_path.parent.iterdir()}
    api.export()
    # 受け取る前に切れても、残らない
    with api.client.stream("POST", INTERNAL, json={}):
        assert {p.name for p in settings.database_path.parent.iterdir()} == before
    api.client.__exit__()
    left = settings.database_path.with_name(".export-killed.sqlite")
    left.write_bytes(b"x")
    with TestClient(create_app(settings, store)):
        assert not left.exists()
    assert settings.database_path.exists()


def _sqlite_error(code: int) -> sqlite3.DatabaseError:
    error = sqlite3.DatabaseError()
    error.sqlite_errorcode = code
    return error


@pytest.mark.parametrize(
    ("error", "title"),
    [
        (OSError(), "空き容量"),
        (_sqlite_error(sqlite3.SQLITE_FULL), "空き容量"),
        (_sqlite_error(sqlite3.SQLITE_BUSY), "少し待って"),
        (_sqlite_error(sqlite3.SQLITE_CORRUPT), "壊れています"),
    ],
)
def test_failure_to_copy_is_told(
    api: Api, monkeypatch: pytest.MonkeyPatch, error: Exception, title: str
) -> None:
    def fail(*_: object) -> None:
        raise error

    monkeypatch.setattr("service_platform.export.vacuum_into", fail)
    response = api.client.post(INTERNAL, json={})
    assert (response.status_code, response.json()["code"]) == (500, "export_failed")
    assert title in response.json()["title"]


def test_export_is_not_in_the_public_api(api: Api) -> None:
    assert INTERNAL not in json.dumps(api.get("/openapi.json"))
    assert api.client.get(f"/api/books/v1{INTERNAL}").status_code == 404


@pytest.mark.objectstore
def test_file_damaged_in_the_real_store_is_told_apart(
    gateway: str, gateway_root: Path, tmp_path: Path
) -> None:
    """保管場所が自分で気付く壊れ方も、接続できないことと取り違えない。"""
    settings = Settings(
        tmp_path / "books.sqlite",
        tmp_path / "backup",
        gateway,
        "damaged",
        "test-access",
        "test-secret",
    )
    with TestClient(create_app(settings)) as client:
        api = Api(client, settings, client.app.state.services.store)  # type: ignore[attr-defined]
        ids = [api.document(_pdf(t), kind="OTHER")["id"] for t in "abc"]
        for path, change in zip(
            sorted((gateway_root / "damaged").rglob("documents/*/*")), "xy", strict=False
        ):
            content = path.read_bytes()
            path.write_bytes(content[:-1] + change.encode() if change == "x" else content[:-3])
        _, failed = api.export()
        assert isinstance(failed, Failure)
        assert len(failed.problems) == 2
        assert {p.reason for p in failed.problems} == {"DAMAGED"}
        _, part = _part(api, *ids)
        assert len(part.excluded) == 2
        assert api.post("/backups", {})["excluded_count"] == 2
        # 同じファイルを登録し直すと、保管場所の実物も直る
        for text in "abc":
            api.document(_pdf(text), kind="OTHER")
        _, part = _part(api)
        assert part.excluded == ()


def test_expenses_without_a_file_are_listed(api: Api) -> None:
    """ZIP に無い領収書が、どこにあるかを答えられる。"""
    shop = _partner(api, "=架空商店")
    attached = _receipt(api, "a", shop)
    api.entry("supplies", "cash", 11000, "2026-12-05", document_ids=[attached])
    ids = []
    for amount, day in ((300, "2026-04-03"), (200, "2026-04-02"), (100, "2026-04-01")):
        lines = [
            {"side": "DEBIT", "account_code": "supplies", "amount": amount, "partner_id": shop},
            {"side": "DEBIT", "account_code": "utilities", "amount": 10},
            {"side": "DEBIT", "account_code": "owner_draw", "amount": 5},
            {"side": "CREDIT", "account_code": "cash", "amount": amount + 15},
        ]
        body = {"entry_date": day, "description": f"{amount} の買い物", "lines": lines}
        ids.append(api.post("/journal-entries", body)["id"])
    # 売上は、対象にしない
    api.entry("cash", "sales", 5000, "2026-04-10")
    decide = "/journal-entries/document-handling"
    api.post(decide, {"entry_ids": [ids[0]], "handling": "PAPER", "reason": None})
    api.post(decide, {"entry_ids": [ids[1]], "handling": "NONE", "reason": "自動販売機"})
    files, part = _part(api)
    raw = files["expenses-without-files/2026.csv"]
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    assert [r[1:9] for r in rows[1:]] == [
        [
            "2026-04-01",
            "115",
            "110",
            "'=架空商店",
            "消耗品費、水道光熱費",
            "100 の買い物",
            "扱いが決まっていない",
            "",
        ],
        [
            "2026-04-02",
            "215",
            "210",
            "'=架空商店",
            "消耗品費、水道光熱費",
            "200 の買い物",
            "領収書は無い",
            "自動販売機",
        ],
        [
            "2026-04-03",
            "315",
            "310",
            "'=架空商店",
            "消耗品費、水道光熱費",
            "300 の買い物",
            "紙で保管している",
            "",
        ],
    ]
    assert rows[0][2:4] == ["仕訳の合計", "経費の金額"]
    [note] = [n for n in part.notes if "領収書" in n]
    assert (
        "経費が 3 件あります（紙で保管している 1 件、領収書は無い 1 件、扱いが決まっていない 1 件）"
        in note
    )


def test_expense_on_paper_is_told_even_when_everything_is_decided(api: Api) -> None:
    entry = api.entry("supplies", "cash", 11000, "2026-04-01")["id"]
    body = {"entry_ids": [entry], "handling": "PAPER", "reason": None}
    api.post("/journal-entries/document-handling", body)
    _, part = _part(api)
    assert any("1 件あります（紙で保管している 1 件）" in note for note in part.notes)
