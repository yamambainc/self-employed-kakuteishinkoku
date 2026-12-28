"""決算サービスへの問い合わせ。待つ間は、データベースの読み取りを続けない。"""

from filing.types.closings import ClosingStatus, ImportedClosing, Status
from filing.types.finalization import Statuses
from filing.usecase import closings, finalization, reports
from filing.usecase.context import Context
from filing.usecase.resources import Resources


def compare(resources: Resources, actor: str, year: int) -> ClosingStatus:
    return closings.compare(resources.books, year, _imported(resources, actor, year))


def _imported(resources: Resources, actor: str, year: int) -> ImportedClosing | None:
    with resources.database.read() as connection:
        return closings.imported(Context(connection, actor), year)


def for_check(resources: Resources, actor: str, year: int) -> Statuses:
    """この年分と、前の年分の、照合の結果。"""
    return Statuses(
        current=compare(resources, actor, year).status,
        previous=_previous(resources, actor, year),
    )


def for_finalizing(resources: Resources, actor: str, year: int) -> Statuses:
    """この年分の決算を、決算サービスに確かめられなければ、確定しない。"""
    imported = _imported(resources, actor, year)
    current = closings.compare_strictly(resources.books, year, imported).status
    return Statuses(current=current, previous=_previous(resources, actor, year))


def _previous(resources: Resources, actor: str, year: int) -> Status | None:
    with resources.database.read() as connection:
        previous = finalization.previous_year(Context(connection, actor), year)
    return compare(resources, actor, previous).status if previous else None


def for_report(resources: Resources, actor: str, year: int, acknowledged: Status | None) -> Status:
    """確定した年分なら、もとの決算が今も最新かを確かめる。"""
    status = compare(resources, actor, year).status
    with resources.database.read() as connection:
        if reports.is_finalized(Context(connection, actor), year):
            reports.check_status(status, acknowledged)
    return status
