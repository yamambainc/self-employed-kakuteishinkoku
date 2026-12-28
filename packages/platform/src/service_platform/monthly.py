"""毎月 1 回の、自動のバックアップ。"""

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from service_platform.backup import (
    MONTHLY,
    UNWRITABLE,
    Backup,
    BackupDirectory,
    BackupError,
    this_month,
)
from service_platform.problems import Problem

logger = logging.getLogger(__name__)

INTERVAL_SECONDS = 60 * 60
# 失敗した後の、最初の間隔。続けて失敗したら倍にする
RETRY_SECONDS = 60
UNEXPECTED = "予期しない誤りで、保存できませんでした"

State = Literal["DONE", "RUNNING", "WAITING", "FAILED"]


@dataclass(frozen=True)
class MonthlyStatus:
    # YYYY-MM
    month: str
    state: State
    # FAILED のときの理由
    reason: str | None = None
    # DONE のときの、入れられなかった証憑の数
    excluded_count: int = 0


class MonthlyBackup:
    """今月の分が置き場に無ければ取る。

    取れたかは置き場を見て決め、メモリに持つのは、最後の失敗の理由だけとする。
    """

    def __init__(
        self,
        backups: BackupDirectory,
        has_data: Callable[[], bool],
        take: Callable[[str], object],
    ) -> None:
        """take は、受け取った名前で、証憑も含むバックアップを取る。"""
        self._backups = backups
        self._has_data = has_data
        self._take = take
        self._lock = threading.Lock()
        self._stop = threading.Event()
        # 失敗した月と理由
        self._failure: tuple[str, str] | None = None

    def start(self) -> None:
        """起動を待たせないように、別のスレッドで動かす。"""
        threading.Thread(target=self._repeat, name="monthly-backup", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _repeat(self) -> None:
        retry = RETRY_SECONDS
        while not self._stop.is_set():
            self.run()
            if self._failure:
                # 起動の直後は、証憑の保管場所がまだ動いていないことがある
                self._stop.wait(retry)
                retry = min(retry * 2, INTERVAL_SECONDS)
            else:
                self._stop.wait(INTERVAL_SECONDS)
                retry = RETRY_SECONDS

    def status(self) -> MonthlyStatus:
        month = this_month()
        state: State = "WAITING"
        reason = None
        done = self._taken(month)
        if done:
            state = "DONE"
        elif self._lock.locked():
            state = "RUNNING"
        elif self._failure and self._failure[0] == month:
            state, reason = "FAILED", self._failure[1]
        return MonthlyStatus(
            f"{month[:4]}-{month[4:]}", state, reason, len(done.excluded) if done else 0
        )

    def run(self) -> None:
        """今月の分が無ければ取る。失敗は投げずに、status で返す。"""
        with self._lock:
            month = this_month()
            try:
                # 使い始める前の空のデータベースを、その月の分にしない
                if not self._taken(month) and self._has_data():
                    self._take(self._backups.unused_name(MONTHLY))
            except Exception as error:
                logger.warning("monthly backup is not saved: %s", type(error).__name__)
                self._failure = month, _reason(error)
            else:
                self._failure = None

    def _taken(self, month: str) -> Backup | None:
        # 証憑の無いものは、ZIP から戻したデータベースだけの写しなので、数えない
        return next((b for b in self._backups.list(f"{month}*-{MONTHLY}") if b.has_objects), None)


def _reason(error: Exception) -> str:
    if isinstance(error, BackupError):
        return str(error)
    if isinstance(error, Problem):
        return error.title
    return UNWRITABLE if isinstance(error, OSError) else UNEXPECTED
