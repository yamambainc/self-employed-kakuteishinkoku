from typing import Literal

from fastapi import APIRouter
from pydantic import Field
from service_platform.api import Input, Output
from service_platform.backup import Backup as StoredBackup
from service_platform.backup import BackupError, new_name
from service_platform.problems import Problem

from books.api.deps import ServicesDep

router = APIRouter(tags=["システム"])


class IntegrityProblem(Output):
    code: str
    count: int


class Health(Output):
    status: Literal["ok"]
    # 起動時の検査で見つかった、データの誤り
    problems: list[IntegrityProblem]


@router.get("/health", operation_id="getHealth", summary="起動の確認")
def health(found: ServicesDep) -> Health:
    return Health(
        status="ok",
        problems=[IntegrityProblem(code=c, count=n) for c, n in found.problems.items()],
    )


class BackupInput(Input):
    # 2 つのサービスのバックアップを組にするときに、同じ名前を指定する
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


def _fields(backup: StoredBackup) -> Backup:
    return Backup(
        name=backup.name,
        created_at=backup.created_at,
        has_objects=backup.has_objects,
        byte_size=backup.byte_size,
    )


@router.get("/backups", operation_id="listBackups", summary="バックアップの一覧")
def list_backups(found: ServicesDep) -> BackupList:
    return BackupList(items=[_fields(b) for b in found.backups.list()])


@router.post("/backups", operation_id="createBackup", summary="バックアップの取得", status_code=201)
def create_backup(body: BackupInput, found: ServicesDep) -> BackupResult:
    problems = found.inspect()
    try:
        backup = found.backups.create(found.database.path, found.store, body.name or new_name())
    except BackupError as error:
        raise Problem(409, "backup_failed", str(error)) from error
    except OSError as error:
        raise Problem(
            500,
            "backup_failed",
            "バックアップの置き場に書き込めません。空き容量と権限を確かめてください",
        ) from error
    return BackupResult(
        **_fields(backup).model_dump(),
        problems=[IntegrityProblem(code=c, count=n) for c, n in problems.items()],
    )
