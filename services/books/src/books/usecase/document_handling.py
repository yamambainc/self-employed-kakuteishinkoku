"""証憑のファイルが無い経費を、どう扱うかの答え。"""

from dataclasses import asdict

from service_platform.clock import now_utc
from service_platform.problems import conflict, not_found

from books.store import document_handling as store
from books.store.document_handling import StoredHandling
from books.types.document_handling import DocumentHandlingInput, DocumentHandlingResult
from books.usecase.context import Context
from books.usecase.years import get_year, year_closed


def decide(ctx: Context, data: DocumentHandlingInput) -> DocumentHandlingResult:
    """まとめて同じ扱いにする。1 件でも変えられなければ、どれも変えない。"""
    c = ctx.connection
    entry_ids = list(dict.fromkeys(data.entry_ids))
    years = store.years(c, entry_ids)
    if len(years) < len(entry_ids):
        raise not_found("仕訳")
    for year in sorted(set(years.values())):
        if get_year(ctx, year).state == "CLOSED":
            raise year_closed(year)
    targets = store.without_document(c, entry_ids)
    others = [x for x in entry_ids if x not in targets]
    if others:
        raise conflict(
            "document_handling_not_needed",
            "証憑が付いているか、証憑の要らない仕訳があります",
            entry_ids=others,
        )
    value = StoredHandling(data.handling, data.reason) if data.handling else None
    before = store.registered(c, entry_ids)
    changed = [x for x in entry_ids if before.get(x) != value]
    for entry_id in changed:
        _set(ctx, entry_id, before.get(entry_id), value)
    return DocumentHandlingResult(changed_count=len(changed))


def _set(
    ctx: Context, entry_id: str, before: StoredHandling | None, after: StoredHandling | None
) -> None:
    c, now = ctx.connection, now_utc()
    if after is None:
        store.delete(c, entry_id)
    elif before is None:
        store.insert(c, entry_id, after, decided_at=now, actor=ctx.actor)
    else:
        store.update(c, entry_id, after, decided_at=now, actor=ctx.actor)
    ctx.audit(
        "document_handling",
        entry_id,
        "VOID" if after is None else "CREATE" if before is None else "UPDATE",
        asdict(before) if before else None,
        asdict(after) if after else None,
    )


def keep(ctx: Context, before_id: str, after_id: str) -> None:
    """訂正後の仕訳に写す。"""
    found = store.registered(ctx.connection, [before_id]).get(before_id)
    if found:
        _set(ctx, after_id, None, found)
