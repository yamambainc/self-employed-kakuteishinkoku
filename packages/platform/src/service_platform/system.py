"""起動の確認とバックアップの API。どのサービスにも同じものを付ける。"""

from collections.abc import Callable
from typing import Annotated, Any, Literal, Protocol

from fastapi import APIRouter, Depends
from pydantic import Field

from service_platform.api import Input, Output
from service_platform.backup import UNWRITABLE, BackupDirectory, BackupError
from service_platform.backup import Backup as StoredBackup
from service_platform.database import Database
from service_platform.monthly import MonthlyBackup, State
from service_platform.objectstore import ObjectStore
from service_platform.problems import Problem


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


class BackupResult(Backup):
    problems: list[IntegrityProblem]


class BackupList(Output):
    items: list[Backup]


class MonthlyStatus(Output):
    """今月の、自動のバックアップ。WAITING は、次の確認を待っているか、年分がまだ無い。"""

    # YYYY-MM
    month: str
    state: State
    # FAILED のときの理由
    reason: str | None


def _monthly(monthly: MonthlyBackup) -> MonthlyStatus:
    status = monthly.status()
    return MonthlyStatus(month=status.month, state=status.state, reason=status.reason)


def _fields(backup: StoredBackup) -> Backup:
    return Backup(
        name=backup.name,
        created_at=backup.created_at,
        has_objects=backup.has_objects,
        byte_size=backup.byte_size,
    )


class Inspectable(Protocol):
    """起動の処理で作る、サービスの道具の組。"""

    database: Database
    store: ObjectStore
    backups: BackupDirectory
    monthly: MonthlyBackup
    problems: dict[str, int]

    def inspect(self) -> dict[str, int]: ...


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
        problems = found.inspect()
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

    return router
