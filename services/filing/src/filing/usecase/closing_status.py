"""決算サービスへの問い合わせ。待つ間は、データベースの読み取りを続けない。"""

from filing.books_client import BooksUnavailable
from filing.types.closings import ClosingStatus, Status
from filing.types.finalization import Statuses
from filing.usecase import closings, finalization, reports
from filing.usecase.context import Context
from filing.usecase.resources import Resources


def compare(resources: Resources, actor: str, year: int) -> ClosingStatus:
    with resources.database.read() as connection:
        imported = closings.imported(Context(connection, actor), year)
    return closings.compare(resources.books, year, imported)


def for_check(resources: Resources, actor: str, year: int) -> Statuses:
    """この年分と、前の年分の、照合の結果。"""
    with resources.database.read() as connection:
        previous = finalization.previous_year(Context(connection, actor), year)
    return Statuses(
        current=compare(resources, actor, year).status,
        previous=compare(resources, actor, previous).status if previous else None,
    )


def for_finalizing(resources: Resources, actor: str, year: int) -> Statuses:
    """決算サービスに接続できなければ、確定しない。"""
    statuses = for_check(resources, actor, year)
    if statuses.current == "UNKNOWN":
        raise BooksUnavailable
    return statuses


def for_report(resources: Resources, actor: str, year: int, acknowledged: Status | None) -> Status:
    """確定した年分なら、もとの決算が今も最新かを確かめる。"""
    status = compare(resources, actor, year).status
    with resources.database.read() as connection:
        if reports.is_finalized(Context(connection, actor), year):
            reports.check_status(status, acknowledged)
    return status
