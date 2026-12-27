from collections.abc import Callable
from typing import Any

import pytest
from conftest import Api, MemoryStore

Edit = Callable[[bytes, Callable[[list[list[str]]], None]], bytes]


def test_first_import_asks_for_the_source(api: Api, april: bytes) -> None:
    problem = api.upload(april, 422)
    assert problem["code"] == "source_required"
    assert problem["detected"]["account_label"] == "999"
    assert len(problem["detected"]["external_account_hash"]) == 64


def test_import_creates_transactions_from_the_booking_start(
    api: Api, source: Any, april: bytes, store: MemoryStore
) -> None:
    preview = api.upload(april, 200, dry_run=True)
    assert preview["import_id"] is None
    assert (preview["new_count"], preview["duplicate_count"]) == (7, 0)
    assert preview["checks"] == ["BALANCE", "COUNT", "TOTAL"]
    assert preview["period"] == {"from": "2026-04-01", "to": "2026-04-30"}
    assert api.get("/transactions")["total"] == 0
    assert store.objects == {}

    result = api.upload(april, 201)
    assert result["new_count"] == 7
    page = api.get("/transactions")
    assert page["counts"] == {"unposted": 7, "posted": 0}
    assert [t["amount"] for t in page["items"]][:4] == [5500, 3300, 3300, 12000]
    assert list(store.objects.values()) == [april]

    record = api.get("/imports")["items"][0]
    assert record["file_name"] == "statement.csv"
    line = api.get("/source-lines")["items"][0]
    assert line["origins"] == [
        {"document_id": record["document_id"], "file_name": "statement.csv", "row_no": 2}
    ]


def _card(api: Api, content: bytes, start: str) -> Any:
    detected = api.upload(content, 422)["detected"]
    return api.post(
        "/import-sources",
        {
            "name": "カード",
            "nature": "LEDGER",
            "ledger_account_code": "accrued_liabilities",
            "booking_started_on": start,
            "external_account_hash": detected["external_account_hash"],
        },
    )


def test_lines_before_the_booking_start_have_no_transaction(api: Api, april: bytes) -> None:
    card = _card(api, april, "2026-04-18")
    result = api.upload(april)
    assert (result["new_count"], result["before_booking_count"]) == (7, 4)
    assert api.get("/transactions")["total"] == 3
    assert api.get("/source-lines")["total"] == 7
    assert api.get("/import-sources")["items"][0]["before_booking_count"] == 4

    path = f"/import-sources/{card['id']}"
    later = api.patch(path, {"booking_started_on": "2026-04-20"}, 409)
    assert later["code"] == "import_source_in_use"
    # 早めると、抜けていた取引が作られる
    changed = api.patch(path, {"booking_started_on": "2026-04-10"})
    assert changed["before_booking_count"] == 0
    assert api.get("/transactions")["total"] == 7
    assert api.services.inspect() == {}


def test_bank_account_starts_with_the_books(api: Api, source: Any, april: bytes) -> None:
    assert source["booking_started_on"] == "2026-01-01"
    path = f"/import-sources/{source['id']}"
    problem = api.patch(path, {"booking_started_on": "2026-02-01"}, 422)
    assert problem["code"] == "invalid_import_source"


@pytest.mark.parametrize("order", [("may", "april"), ("may", "april_may"), ("april_may", "may")])
def test_older_statements_can_come_later(
    api: Api, source: Any, order: tuple[str, str], request: pytest.FixtureRequest
) -> None:
    for name in order:
        assert api.upload(request.getfixturevalue(name))["before_booking_count"] == 0
    assert api.get("/transactions")["total"] == 11
    assert api.services.inspect() == {}


def test_missing_transaction_is_reported(api: Api, source: Any, april: bytes) -> None:
    api.upload(april)
    with api.services.database.write() as c:
        c.exec_driver_sql(
            "UPDATE transaction_link SET unlinked_at = 'x', unlinked_by = 'x' "
            "WHERE id = (SELECT min(id) FROM transaction_link)"
        )
    assert api.services.inspect() == {"missing_transaction": 1}
    assert api.get("/import-sources")["items"][0]["unbooked_count"] == 1
    # 取込元を保存し直すと、抜けていた取引を作る
    assert api.patch(f"/import-sources/{source['id']}", {})["unbooked_count"] == 0
    assert api.services.inspect() == {}


def test_overlapping_file_adds_only_new_lines(
    api: Api, source: Any, april: bytes, april_may: bytes, may: bytes
) -> None:
    api.upload(april)
    result = api.upload(april_may)
    assert (result["new_count"], result["duplicate_count"]) == (4, 7)
    result = api.upload(may)
    assert (result["new_count"], result["duplicate_count"]) == (0, 4)
    assert api.get("/transactions")["total"] == 11
    # 重複した明細は、両方のファイルからたどれる
    assert len(api.get("/source-lines")["items"][0]["origins"]) == 2


def test_same_file_is_rejected(api: Api, source: Any, april: bytes) -> None:
    api.upload(april)
    assert api.upload(april, 409, dry_run=True)["code"] == "file_already_imported"
    assert api.upload(april, 409)["code"] == "file_already_imported"


def test_repeated_request_returns_the_first_result(api: Api, source: Any, april: bytes) -> None:
    headers = {"Idempotency-Key": "import-april"}
    files = {"file": ("statement.csv", april)}
    first = api.call("POST", "/imports", 201, files=files, headers=headers)
    assert api.call("POST", "/imports", 201, files=files, headers=headers) == first
    assert api.get("/imports")["total"] == 1


def test_conflicting_statement_is_rejected(
    api: Api, source: Any, april: bytes, edit: Edit, store: MemoryStore
) -> None:
    api.upload(april)

    def change(rows: list[list[str]]) -> None:
        # 1 件目の出金を 100 円減らし、2 件目を 100 円増やす。合計と残高は変わらない
        rows[1][6], rows[2][6] = "5400", "3400"

    problem = api.upload(edit(april, change), 409)
    assert problem["code"] == "statement_conflict"
    assert problem["dates"] == ["2026-04-10"]
    assert len(store.objects) == 1


def test_balance_must_continue_from_the_previous_period(
    api: Api, source: Any, april: bytes, may: bytes, edit: Edit
) -> None:
    def shift(rows: list[list[str]]) -> None:
        rows[0][16] = str(int(rows[0][16]) + 1)
        rows[-2][6] = str(int(rows[-2][6]) + 1)

    api.upload(april)
    problem = api.upload(edit(may, shift), 409)
    assert problem["code"] == "balance_discontinuity"
    assert problem["dates"] == ["2026-04-30"]


def test_balance_must_continue_to_the_next_period(
    api: Api, source: Any, april: bytes, may: bytes, edit: Edit
) -> None:
    def shift(rows: list[list[str]]) -> None:
        rows[0][16] = str(int(rows[0][16]) + 1)
        rows[-2][6] = str(int(rows[-2][6]) + 1)

    api.upload(may)
    assert api.upload(edit(april, shift), 409)["code"] == "balance_discontinuity"
    assert api.upload(april)["missing_periods"] == []


def test_gap_between_files_is_reported(
    api: Api, source: Any, april: bytes, may: bytes, edit: Edit
) -> None:
    def later(rows: list[list[str]]) -> None:
        rows[0][3], rows[0][4], rows[0][5] = "080801", "080701", "080731"
        for row in rows[1:-2]:
            row[2] = row[3] = "0807" + row[2][4:]

    def moved(rows: list[list[str]]) -> None:
        later(rows)
        for row, column in ((rows[0], 16), (rows[-2], 6)):
            row[column] = str(int(row[column]) + 1)

    api.upload(april)
    # 残高がつながれば、間に明細は無かったとみなす
    assert api.upload(edit(may, later), dry_run=True)["missing_periods"] == []
    result = api.upload(edit(may, moved))
    assert result["missing_periods"] == [{"from": "2026-05-01", "to": "2026-06-30"}]


def test_object_store_outage_stops_only_the_import(
    api: Api, source: Any, april: bytes, store: MemoryStore
) -> None:
    store.is_down = True
    assert api.upload(april, 200, dry_run=True)["new_count"] == 7
    assert api.upload(april, 503)["code"] == "object_store_unavailable"
    assert api.get("/transactions")["total"] == 0
    store.is_down = False
    api.upload(april)


BROKEN: dict[str, Callable[[list[list[str]]], None]] = {
    "データの件数": lambda r: r[-2].__setitem__(7, "8"),
    "出金の件数": lambda r: r[-2].__setitem__(3, "5"),
    "出金の合計": lambda r: r[-2].__setitem__(4, "1"),
    "取引後残高": lambda r: r[-2].__setitem__(6, "1"),
    "レコードの総件数": lambda r: r[-1].__setitem__(1, "99"),
    "項目の数": lambda r: r[1].append(""),
    "並び": lambda r: r.pop(),
    "日付": lambda r: r[1].__setitem__(2, "080431"),
    "期間の外": lambda r: r[1].__setitem__(2, "080331"),
    "金額": lambda r: r[1].__setitem__(6, "5,500"),
    "入払区分": lambda r: r[1].__setitem__(4, "3"),
    "取引区分": lambda r: r[1].__setitem__(5, "99"),
    "口座数": lambda r: r[-1].__setitem__(2, "2"),
}


@pytest.mark.parametrize("name", BROKEN)
def test_broken_file_is_rejected(
    api: Api, source: Any, april: bytes, edit: Edit, name: str
) -> None:
    problem = api.upload(edit(april, BROKEN[name]), 422)
    assert problem["code"] == "invalid_file"
    assert problem["errors"]
    assert api.get("/source-lines")["total"] == 0


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda b: b.replace("ｶｸｳ".encode("cp932"), b"\x81\xad"), "unsupported_file_type"),
        (lambda b: b.replace(b"\r\n", b"\n"), "invalid_file"),
        (lambda b: b.replace(b'"0310"', b'"0001"'), "unsupported_format"),
        (lambda _: b"date,amount\r\n", "unsupported_format"),
    ],
)
def test_other_files_are_rejected(
    api: Api, source: Any, april: bytes, change: Callable[[bytes], bytes], code: str
) -> None:
    assert api.upload(change(april), 422)["code"] == code


def test_account_must_match_the_chosen_source(
    api: Api, source: Any, april: bytes, edit: Edit
) -> None:
    other = edit(april, lambda r: r[0].__setitem__(12, "1111111"))
    assert api.upload(other, 422)["code"] == "source_required"
    assert api.upload(other, 422, source_id=source["id"])["code"] == "source_account_mismatch"


def test_errors_do_not_contain_values(api: Api, source: Any, april: bytes, edit: Edit) -> None:
    problem = api.upload(edit(april, lambda r: r[1].__setitem__(6, "SECRET")), 422)
    assert "SECRET" not in str(problem)
