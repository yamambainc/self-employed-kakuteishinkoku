"""books と filing から、材料を受け取る。"""

import http.client
import json
import tarfile
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from typing import IO, Protocol
from urllib.parse import urlsplit

from export_contract import Check, Request
from service_platform.problems import Problem

PATH = "/internal/export"
CONNECT_SECONDS = 3
# 証憑を全部照合する間、何も届かないことがある
READ_SECONDS = 30 * 60


class SourceUnavailable(Exception):
    """サービスが動いていない。"""


class Source(Protocol):
    def check(self) -> Check: ...

    def open(self, allowed: Collection[str]) -> Iterator[tuple[tarfile.TarInfo, IO[bytes]]]:
        """tar のファイルを、届いた順に返す。"""
        ...


class HttpSource:
    def __init__(self, base_url: str) -> None:
        address = urlsplit(base_url)
        self._host, self._port = address.hostname or "", address.port or 80

    def check(self) -> Check:
        with self._send("GET") as response:
            return Check.model_validate_json(response.read())

    def open(self, allowed: Collection[str]) -> Iterator[tuple[tarfile.TarInfo, IO[bytes]]]:
        body = Request(allowed=tuple(allowed)).model_dump_json()
        with (
            self._send("POST", body) as response,
            tarfile.open(fileobj=response, mode="r|") as archive,
        ):
            for member in archive:
                content = archive.extractfile(member)
                if content is None:
                    raise ValueError
                yield member, content

    @contextmanager
    def _send(self, method: str, body: str | None = None) -> Iterator[http.client.HTTPResponse]:
        # compose のネットワークの中だけで接続する。http.client は、環境変数のプロキシを使わない
        connection = http.client.HTTPConnection(self._host, self._port, timeout=CONNECT_SECONDS)
        try:
            try:
                connection.connect()
            except OSError as error:
                raise SourceUnavailable from error
            assert connection.sock is not None
            connection.sock.settimeout(READ_SECONDS)
            connection.request(method, PATH, body, {"Content-Type": "application/json"})
            response = connection.getresponse()
            if response.status != 200:
                raise _problem(response)
            yield response
        finally:
            connection.close()


def _problem(response: http.client.HTTPResponse) -> Problem:
    try:
        body = json.loads(response.read())
        return Problem(response.status, body["code"], body["title"])
    except ValueError, KeyError, TypeError:
        return Problem(502, "export_failed", "サービスから、出力の材料を受け取れませんでした")
