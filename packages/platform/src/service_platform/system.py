"""起動の確認とバックアップの API。どのサービスにも同じものを付ける。"""

from collections.abc import Callable
from typing import Annotated, Any, Literal, Protocol

from export_contract import File, Reason
from fastapi import APIRouter, Depends, UploadFile
from fastapi import File as FormFile
from pydantic import Field
from sqlalchemy import MetaData

from service_platform import losses
from service_platform.api import Input, Output
from service_platform.backup import UNWRITABLE, BackupDirectory, BackupError
from service_platform.backup import Backup as StoredBackup
from service_platform.commands import actor
from service_platform.database import Database
from service_platform.files import receive
from service_platform.monthly import MonthlyBackup, State
from service_platform.objectstore import ObjectDamaged, ObjectStore, ObjectStoreUnavailable
from service_platform.problems import Problem, conflict, not_found, unprocessable


class IntegrityProblem(Output):
    code: str
    count: int


class Health(Output):
    status: Literal["ok"]
    # 起動時の検査で見つかった、データの誤り
    problems: list[IntegrityProblem]


class BackupInput(Input):
    # 省くと、今の日時から決める。一覧で並べたいときは、サービスの間で同じ名前にできる
    name: str | None = Field(default=None, pattern=r"^[0-9]{8}-[0-9]{6}$")


class Backup(Output):
    name: str
    created_at: str
    # 証憑のファイルも入っているか
    has_objects: bool
    byte_size: int
    # どこにも正しいファイルが無く、入れられなかった証憑の数
    excluded_count: int


class BackupResult(Backup):
    problems: list[IntegrityProblem]


class BackupList(Output):
    items: list[Backup]


class BrokenDocument(Output):
    """最後のバックアップに入れられず、元のファイルも無いとは確かめていない証憑。"""

    document_id: str
    label: str
    file_name: str | None
    transaction_date: str | None
    amount: int | None
    counterparty: str | None
    reason: Reason
    # 保管場所のファイルは、もう直っている。バックアップを取り直せば入る
    is_repaired: bool


class BrokenDocuments(Output):
    items: list[BrokenDocument]


class MonthlyStatus(Output):
    """今月の、自動のバックアップ。WAITING は、次の確認を待っているか、年分がまだ無い。"""

    # YYYY-MM
    month: str
    state: State
    # FAILED のときの理由
    reason: str | None
    # DONE のときの、入れられなかった証憑の数
    excluded_count: int


def _monthly(monthly: MonthlyBackup) -> MonthlyStatus:
    status = monthly.status()
    return MonthlyStatus(
        month=status.month,
        state=status.state,
        reason=status.reason,
        excluded_count=status.excluded_count,
    )


def _broken(found: Inspectable) -> BrokenDocuments:
    latest = found.backups.latest_with_objects()
    if latest is None or not latest.excluded:
        return BrokenDocuments(items=[])
    reasons = {id_: x.reason for x in latest.excluded for id_ in x.document_ids}
    return BrokenDocuments(
        items=[
            BrokenDocument(
                document_id=f.key,
                label=f.label,
                file_name=f.file_name,
                transaction_date=f.transaction_date,
                amount=f.amount,
                counterparty=f.counterparty,
                reason=reasons[f.key],
                is_repaired=_is_intact(found.store, f),
            )
            for f in found.documents()
            if f.key in reasons and not f.lost_at
        ]
    )


def _is_intact(store: ObjectStore, file: File) -> bool:
    try:
        store.load(file.object_key or "", file.sha256)
    except FileNotFoundError, ObjectDamaged, ObjectStoreUnavailable:
        return False
    return True


def _fields(backup: StoredBackup) -> Backup:
    return Backup(
        name=backup.name,
        created_at=backup.created_at,
        has_objects=backup.has_objects,
        byte_size=backup.byte_size,
        excluded_count=len(backup.excluded),
    )


class Inspectable(Protocol):
    """起動の処理で作る、サービスの道具の組。"""

    database: Database
    store: ObjectStore
    backups: BackupDirectory
    monthly: MonthlyBackup
    metadata: MetaData
    problems: dict[str, int]

    def inspect(self) -> dict[str, int]: ...
    def documents(self) -> list[File]: ...


def create_router(services: Callable[..., Any]) -> APIRouter:
    """services は、要求からサービスの道具の組を取り出す依存関係。"""
    router = APIRouter(tags=["システム"])
    Found = Annotated[Inspectable, Depends(services)]  # noqa: N806

    @router.get("/health", operation_id="getHealth", summary="起動の確認")
    def health(found: Found) -> Health:
        return Health(
            status="ok",
            problems=[IntegrityProblem(code=c, count=n) for c, n in found.problems.items()],
        )

    @router.get("/backups", operation_id="listBackups", summary="バックアップの一覧")
    def list_backups(found: Found) -> BackupList:
        return BackupList(items=[_fields(b) for b in found.backups.list()])

    @router.post(
        "/backups", operation_id="createBackup", summary="バックアップの取得", status_code=201
    )
    def create_backup(body: BackupInput, found: Found) -> BackupResult:
        problems = found.problems = found.inspect()
        try:
            backup = found.backups.create(
                found.database.path, found.store, body.name or found.backups.unused_name()
            )
        except BackupError as error:
            raise Problem(409, "backup_failed", str(error)) from error
        except OSError as error:
            raise Problem(
                500,
                "backup_failed",
                UNWRITABLE,
            ) from error
        return BackupResult(
            **_fields(backup).model_dump(),
            problems=[IntegrityProblem(code=c, count=n) for c, n in problems.items()],
        )

    @router.get(
        "/backups/monthly",
        operation_id="getMonthlyBackup",
        summary="今月の自動のバックアップの状態",
    )
    def monthly_backup(found: Found) -> MonthlyStatus:
        return _monthly(found.monthly)

    @router.post(
        "/backups/monthly",
        operation_id="retryMonthlyBackup",
        summary="今月の自動のバックアップのやり直し",
    )
    def retry_monthly_backup(found: Found) -> MonthlyStatus:
        """今月の分が無ければ取る。取れなかったことは、state と reason で返す。"""
        found.monthly.run()
        return _monthly(found.monthly)

    @router.get(
        "/backups/broken-documents",
        operation_id="listBrokenDocuments",
        summary="最後のバックアップに入れられなかった証憑",
    )
    def broken_documents(found: Found) -> BrokenDocuments:
        return _broken(found)

    @router.post(
        "/backups/broken-documents",
        operation_id="repairDocument",
        summary="壊れた証憑のファイルの入れ直し",
    )
    def repair_document(file: Annotated[UploadFile, FormFile()], found: Found) -> BrokenDocuments:
        """証憑の行は増やさない。登録したときと同じ内容のファイルだけを受け付ける。"""
        with receive(file.file, file.filename) as received:
            known = {f.sha256 for f in found.documents()}
            if received.sha256 not in known:
                raise unprocessable(
                    "document_not_matched",
                    "登録したときのファイルと、内容が違います。別のファイルを選んでください",
                )
            found.store.put(received.object_key, received.body)
            with found.database.write() as connection:
                losses.close(connection, found.metadata, received.object_key)
        found.problems = found.inspect()
        return _broken(found)

    @router.post(
        "/backups/broken-documents/{document_id}/lost",
        operation_id="recordLostDocument",
        summary="証憑の元のファイルも無いことを確かめた記録",
    )
    def record_lost(
        document_id: str, found: Found, who: Annotated[str, Depends(actor)]
    ) -> BrokenDocuments:
        """知らせと検査から外す。証憑の行と、結び付けは変えない。"""
        file = next((f for f in found.documents() if f.key == document_id), None)
        if file is None or file.object_key is None:
            raise not_found("証憑")
        try:
            found.store.load(file.object_key, file.sha256)
        except FileNotFoundError, ObjectDamaged:
            with found.database.write() as connection:
                losses.record(connection, found.metadata, file.object_key, who)
        else:
            raise conflict("document_file_exists", "この証憑のファイルは、保管場所にあります")
        found.problems = found.inspect()
        return _broken(found)

    return router
