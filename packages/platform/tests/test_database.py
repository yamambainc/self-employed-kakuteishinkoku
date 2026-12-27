import threading
from pathlib import Path

import pytest
from service_platform.database import Database
from sqlalchemy.exc import OperationalError


@pytest.fixture
def database(tmp_path: Path) -> Database:
    database = Database(tmp_path / "test.sqlite")
    with database.write() as c:
        c.exec_driver_sql("CREATE TABLE t (v INTEGER NOT NULL) STRICT")
        c.exec_driver_sql("INSERT INTO t VALUES (0)")
    return database


def test_connection_settings(database: Database) -> None:
    with database.write() as c:
        assert c.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"
        assert c.exec_driver_sql("PRAGMA synchronous").scalar() == 2
        assert c.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
        assert c.exec_driver_sql("PRAGMA busy_timeout").scalar() == 5000


def test_reader_cannot_write(database: Database) -> None:
    with pytest.raises(OperationalError), database.read() as c:
        c.exec_driver_sql("INSERT INTO t VALUES (1)")


def test_failed_transaction_undoes_ddl_and_rows(database: Database) -> None:
    with pytest.raises(RuntimeError), database.write() as c:
        c.exec_driver_sql("CREATE TABLE u (v INTEGER)")
        c.exec_driver_sql("INSERT INTO t VALUES (1)")
        raise RuntimeError
    with database.read() as c:
        assert c.exec_driver_sql("SELECT count(*) FROM t").scalar() == 1
        assert c.exec_driver_sql("SELECT count(*) FROM sqlite_schema WHERE name='u'").scalar() == 0


def test_reader_sees_one_state(database: Database) -> None:
    with database.read() as r:
        assert r.exec_driver_sql("SELECT v FROM t").scalar() == 0
        with database.write() as w:
            w.exec_driver_sql("UPDATE t SET v = 9")
        assert r.exec_driver_sql("SELECT v FROM t").scalar() == 0


def test_writers_take_turns(database: Database) -> None:
    def add() -> None:
        for _ in range(20):
            with database.write() as c:
                v = c.exec_driver_sql("SELECT v FROM t").scalar_one()
                c.exec_driver_sql("UPDATE t SET v = ?", (v + 1,))

    threads = [threading.Thread(target=add) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    with database.read() as c:
        assert c.exec_driver_sql("SELECT v FROM t").scalar() == 100
