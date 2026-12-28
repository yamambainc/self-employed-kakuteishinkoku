"""出力の 1 回ごとの状態。プロセスのメモリにだけ持つ。"""

import logging
import threading
from collections import OrderedDict
from collections.abc import Iterator, Mapping, Sequence

from export_contract import Excluded, Part, Service
from service_platform.clock import now_utc
from service_platform.ids import new_id
from service_platform.problems import Problem, conflict, not_found

from exporter import archive, texts
from exporter.archive import ExportFailed
from exporter.sources import Source, SourceUnavailable
from exporter.types import BrokenFile, Export, ExportInput

logger = logging.getLogger(__name__)

# 画面を開いたままくり返しても、メモリが増え続けないようにする
KEPT = 20
STOPPED = "ダウンロードが途中で止まりました。もう一度出力してください"


class Job:
    def __init__(self, sources: Mapping[Service, Source], request: ExportInput) -> None:
        self.id = new_id()
        self._created_at = now_utc()
        self._sources = sources
        self._allowed: dict[Service, set[str]] = {}
        for file in request.allowed:
            self._allowed.setdefault(file.service, set()).add(file.key)
        only = "" if len(sources) > 1 else f"-{next(iter(sources))}-only"
        name = f"{texts.local(self._created_at):%Y%m%d-%H%M%S}"
        self._lock = threading.Lock()
        self.view = Export(
            id=self.id,
            state="READY",
            services=list(sources),
            unavailable=[],
            problems=[],
            notes=[],
            file_name=f"kakuteishinkoku-{name}{only}.zip",
            byte_size=0,
            sent_bytes=0,
            reason=None,
        )

    def check(self) -> None:
        """渡し始める前に分かる問題があれば、確認を待つ状態にする。"""
        for service, source in self._sources.items():
            try:
                found = source.check()
            except SourceUnavailable:
                self.view.unavailable.append(service)
                continue
            self.view.byte_size += found.byte_size
            allowed = self._allowed.get(service, set())
            self.view.problems += _broken(
                service, [p for p in found.problems if p.file.key not in allowed]
            )
        if self.view.unavailable or self.view.problems:
            self.view.state = "NEEDS_CONFIRMATION"

    def begin(self) -> None:
        with self._lock:
            if self.view.state != "READY":
                raise conflict(
                    "export_used", "この出力は、もう使えません。画面から、もう一度出力してください"
                )
            self.view.state = "RUNNING"

    def stream(self) -> Iterator[bytes]:
        """途中で失敗したら例外にして接続を切り、ブラウザに、失敗したダウンロードと伝える。"""
        try:
            for chunk in archive.build(
                self._sources, self._allowed, self._created_at, self._add_notes
            ):
                self.view.sent_bytes += len(chunk)
                yield chunk
        except ExportFailed as error:
            for service, problems in error.problems.items():
                self.view.problems += _broken(service, problems)
            self._fail(error.title)
            raise
        except Problem as error:
            self._fail(error.title)
            raise ExportFailed(error.title) from None
        except Exception as error:
            logger.warning("export is not completed: %s", type(error).__name__)
            self._fail(archive.UNEXPECTED)
            raise ExportFailed(archive.UNEXPECTED) from None
        self.view.state = "DONE"

    def finish(self) -> None:
        """渡すのをやめたとき。最後まで渡していなければ、失敗とする。"""
        if self.view.state == "RUNNING":
            self._fail(STOPPED)

    def _add_notes(self, part: Part) -> None:
        self.view.notes += part.notes

    def _fail(self, reason: str) -> None:
        self.view.reason = reason
        self.view.state = "FAILED"


def _broken(service: Service, problems: Sequence[Excluded]) -> list[BrokenFile]:
    return [
        BrokenFile(
            service=service,
            key=p.file.key,
            label=p.file.label,
            reason=p.reason,
            file_name=p.file.file_name,
            transaction_date=p.file.transaction_date,
            amount=p.file.amount,
            counterparty=p.file.counterparty,
        )
        for p in problems
    ]


class Jobs:
    def __init__(self, sources: Mapping[Service, Source]) -> None:
        self._sources = sources
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._lock = threading.Lock()

    def create(self, request: ExportInput) -> Job:
        job = Job({s: x for s, x in self._sources.items() if s in request.services}, request)
        job.check()
        with self._lock:
            self._jobs[job.id] = job
            while len(self._jobs) > KEPT:
                self._jobs.popitem(last=False)
        return job

    def find(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise not_found("出力")
        return job
