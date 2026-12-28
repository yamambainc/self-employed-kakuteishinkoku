"""決算サービスから、決算スナップショットを読む。"""

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol

from service_platform.problems import Problem

PREFIX = "/api/books/v1"
TIMEOUT_SECONDS = 10
# 内容の上限。1 年分の決算は、これより十分に小さい
MAX_BYTES = 20 * 1024 * 1024


class BooksUnavailable(Problem):
    def __init__(self) -> None:
        super().__init__(
            503,
            "books_unavailable",
            "決算サービスに接続できません。起動しているか確かめてください",
        )


class BooksTimeout(BooksUnavailable):
    """接続はできたが、時間内に応答が返らなかった。"""

    def __init__(self) -> None:
        Problem.__init__(
            self,
            504,
            "books_timeout",
            "決算サービスは動いていますが、応答に時間がかかっています。"
            "ほかの処理が終わるのを少し待ってから、もう一度試してください",
        )


@dataclass(frozen=True)
class Reply:
    status: int
    body: bytes
    content_sha256: str | None = None

    def json(self) -> Any:
        try:
            return json.loads(self.body)
        except ValueError as error:
            raise BooksUnavailable from error


class Transport(Protocol):
    """GET だけをする。接続できなければ BooksUnavailable、遅ければ BooksTimeout にする。"""

    def get(self, path: str) -> Reply: ...


class HttpTransport:
    def __init__(self, base_url: str) -> None:
        self._base = base_url + PREFIX
        # 環境変数のプロキシを通さず、compose のネットワークの中だけで接続する
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def get(self, path: str) -> Reply:
        request = urllib.request.Request(  # noqa: S310
            self._base + path, headers={"X-Actor": "client:filing"}
        )
        try:
            with self._opener.open(request, timeout=TIMEOUT_SECONDS) as response:
                body = response.read(MAX_BYTES + 1)
                if len(body) > MAX_BYTES:
                    raise BooksUnavailable
                return Reply(response.status, body, response.headers.get("X-Content-SHA256"))
        except urllib.error.HTTPError as error:
            with error:
                if error.code >= 500:
                    raise BooksUnavailable from error
                return Reply(error.code, error.read(MAX_BYTES))
        except TimeoutError as error:
            # 接続するまでの時間切れは URLError になるので、ここには来ない
            raise BooksTimeout from error
        except OSError as error:
            raise BooksUnavailable from error


@dataclass(frozen=True)
class Snapshot:
    """決算スナップショットの版の情報。TRIAL では id と revision が空になる。"""

    id: str | None
    year: int
    kind: str
    revision: int | None
    content_sha256: str
    created_at: str | None
    withdrawn_at: str | None

    @staticmethod
    def of(data: Any) -> Snapshot:
        try:
            return Snapshot(**{name: data[name] for name in Snapshot.__dataclass_fields__})
        except (KeyError, TypeError) as error:
            raise BooksUnavailable from error


@dataclass(frozen=True)
class Trial:
    snapshot: Snapshot
    notes: list[str]
    content: bytes


class BooksClient:
    """決算サービスのうち、決算スナップショットを読む API だけを呼ぶ。"""

    def __init__(self, transport: Transport) -> None:
        self._transport = transport

    def current(self, year: int) -> Snapshot | None:
        """現在の版。締めていなければ None。"""
        return self._info(f"/fiscal-years/{year}/snapshots/current")

    def find(self, snapshot_id: str) -> Snapshot | None:
        return self._info(f"/snapshots/{snapshot_id}")

    def content(self, snapshot_id: str) -> bytes:
        reply = self._transport.get(f"/snapshots/{snapshot_id}/content")
        if reply.status != 200:
            raise BooksUnavailable
        return reply.body

    def trial_info(self, year: int) -> Snapshot:
        return Snapshot.of(self._trial(f"/fiscal-years/{year}/trial-snapshot").json())

    def trial(self, year: int) -> Trial:
        info = self._trial(f"/fiscal-years/{year}/trial-snapshot").json()
        reply = self._trial(f"/fiscal-years/{year}/trial-snapshot/content")
        return Trial(Snapshot.of(info), list(info["trial_notes"]), reply.body)

    def _info(self, path: str) -> Snapshot | None:
        reply = self._transport.get(path)
        if reply.status == 404:
            return None
        if reply.status != 200:
            raise BooksUnavailable
        return Snapshot.of(reply.json())

    def _trial(self, path: str) -> Reply:
        reply = self._transport.get(path)
        if reply.status == 200:
            return reply
        data = reply.json()
        reasons = data.get("reasons", []) if isinstance(data, dict) else []
        title = data.get("title", "") if isinstance(data, dict) else ""
        raise Problem(
            409,
            "trial_not_available",
            f"決算サービスが試算を作れません。{title}",
            reasons=reasons,
        )
