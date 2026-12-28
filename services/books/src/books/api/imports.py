from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, Form, Query, UploadFile
from service_platform.files import receive

from books.api.deps import (
    PAGE_LIMIT,
    CommandsDep,
    Cursor,
    DryRun,
    IdempotencyKey,
    Limit,
    ReadContext,
)
from books.domain.statement import Nature
from books.types.imports import ImportPage, ImportResult
from books.types.sources import ExcludeInput, SourceLine, SourceLinePage, SourceLineQuery
from books.types.transactions import LineLinkInput, LinkCandidateList, LinkResult
from books.usecase import imports, sources, transactions
from books.usecase.context import Context

router = APIRouter(tags=["取込"])


@router.post(
    "/imports",
    operation_id="createImport",
    summary="ファイルの取込",
    status_code=201,
    response_model=ImportResult,
)
def create_import(
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
    file: Annotated[UploadFile, File()],
    format: Annotated[str | None, Form()] = None,
    source_id: Annotated[str | None, Form()] = None,
    dry_run: DryRun = False,
) -> Any:
    with receive(file.file, file.filename) as received:
        statement_format, statement = imports.read(received.content(), format)

        def operation(ctx: Context) -> ImportResult:
            return imports.run(
                ctx, received, statement_format, statement, source_id, dry_run=dry_run
            )

        if not dry_run:
            # 取り込めないファイルを保管しないように、先に検査だけを通す
            replayed = commands.is_replay(idempotency_key)
            if not replayed:
                commands.rehearse(operation)
                commands.services.store.put(received.object_key, received.body)
        return commands.post(
            idempotency_key,
            None,
            operation,
            dry_run=dry_run,
            parts=(received.sha256, format or "", source_id or ""),
        )


@router.get("/imports", operation_id="listImports", summary="取込の履歴")
def list_imports(ctx: ReadContext, cursor: Cursor = None, limit: Limit = PAGE_LIMIT) -> ImportPage:
    return imports.history(ctx, cursor, limit)


@router.get("/source-lines", operation_id="listSourceLines", summary="明細の検索")
def list_lines(
    ctx: ReadContext,
    nature: Nature | None = None,
    source_id: str | None = None,
    link: Literal["unlinked", "linked", "excluded"] | None = None,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    q: str | None = None,
    cursor: Cursor = None,
    limit: Limit = PAGE_LIMIT,
) -> SourceLinePage:
    query = SourceLineQuery(
        nature=nature, source_id=source_id, link=link, date_from=date_from, date_to=date_to, q=q
    )
    return sources.search_lines(ctx, query, cursor, limit)


@router.get(
    "/source-lines/{line_id}/link-candidates",
    operation_id="listLinkCandidates",
    summary="利用明細に結び付ける取引の候補",
)
def link_candidates(
    line_id: str,
    ctx: ReadContext,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
) -> LinkCandidateList:
    return transactions.link_candidates(ctx, line_id, date_from, date_to)


@router.post(
    "/source-lines/{line_id}/link",
    operation_id="linkSourceLine",
    summary="利用明細の結び付け",
    response_model=LinkResult,
)
def link_line(
    line_id: str,
    body: LineLinkInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
) -> Any:
    return commands.post(
        idempotency_key, body, lambda ctx: transactions.link_line(ctx, line_id, body), status=200
    )


@router.post(
    "/source-lines/{line_id}/unlink",
    operation_id="unlinkSourceLine",
    summary="利用明細の結び付けの取り消し",
    response_model=SourceLine,
)
def unlink_line(line_id: str, commands: CommandsDep, idempotency_key: IdempotencyKey) -> Any:
    return commands.post(
        idempotency_key, None, lambda ctx: transactions.unlink_line(ctx, line_id), status=200
    )


@router.post(
    "/source-lines/{line_id}/exclude",
    operation_id="excludeSourceLine",
    summary="利用明細を対象外にする",
    response_model=SourceLine,
)
def exclude_line(
    line_id: str,
    body: ExcludeInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
) -> Any:
    return commands.post(
        idempotency_key, body, lambda ctx: sources.exclude_line(ctx, line_id, body), status=200
    )
