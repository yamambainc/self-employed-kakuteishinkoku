"""S3 互換のオブジェクトストレージ。"""

from collections.abc import Iterator
from typing import IO, Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError, FlexibleChecksumError

from service_platform.problems import Problem


class ObjectStoreUnavailable(Problem):
    def __init__(self) -> None:
        super().__init__(
            503,
            "object_store_unavailable",
            "証憑の保管場所に接続できません",
        )


class ObjectDamaged(Exception):
    """保管場所のチェックサムと、読んだ内容が合わない。"""


class ObjectStore:
    def __init__(self, *, endpoint: str, bucket: str, access_key: str, secret_key: str) -> None:
        self._bucket = bucket
        self._ready = False
        self._client: Any = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=access_key or "unset",
            aws_secret_access_key=secret_key or "unset",
            region_name="us-east-1",
            config=Config(
                connect_timeout=3,
                read_timeout=30,
                retries={"total_max_attempts": 2},
                s3={"addressing_style": "path"},
            ),
        )

    def put(self, key: str, body: IO[bytes]) -> None:
        """同じ内容は同じ名前になるので、すでにあれば書かない。"""
        self._ensure_bucket()
        if self.exists(key):
            return
        body.seek(0)
        with _translate():
            self._client.put_object(Bucket=self._bucket, Key=key, Body=body)

    def exists(self, key: str) -> bool:
        try:
            self._client.head_object(Bucket=self._bucket, Key=key)
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
                return False
            raise ObjectStoreUnavailable from error
        except BotoCoreError as error:
            raise ObjectStoreUnavailable from error
        return True

    def read(self, key: str) -> Iterator[bytes]:
        """内容を少しずつ返す。無ければ FileNotFoundError、壊れていれば途中で ObjectDamaged。"""
        try:
            body = self._client.get_object(Bucket=self._bucket, Key=key)["Body"]
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
                raise FileNotFoundError(key) from error
            raise ObjectStoreUnavailable from error
        except BotoCoreError as error:
            raise ObjectStoreUnavailable from error
        return _chunks(body)

    def keys(self) -> set[str]:
        self._ensure_bucket()
        found: set[str] = set()
        token: dict[str, str] = {}
        while True:
            with _translate():
                page = self._client.list_objects_v2(Bucket=self._bucket, **token)
            found.update(item["Key"] for item in page.get("Contents", []))
            if not page.get("IsTruncated"):
                return found
            token = {"ContinuationToken": page["NextContinuationToken"]}

    def _ensure_bucket(self) -> None:
        if self._ready:
            return
        try:
            self._client.create_bucket(Bucket=self._bucket)
        except ClientError as error:
            if error.response["Error"]["Code"] not in (
                "BucketAlreadyOwnedByYou",
                "BucketAlreadyExists",
            ):
                raise ObjectStoreUnavailable from error
        except BotoCoreError as error:
            raise ObjectStoreUnavailable from error
        self._ready = True


class _translate:  # noqa: N801
    def __enter__(self) -> None:
        return None

    def __exit__(self, _type: object, error: BaseException | None, _trace: object) -> None:
        if isinstance(error, (ClientError, BotoCoreError)):
            raise ObjectStoreUnavailable from error


def _chunks(body: Any) -> Iterator[bytes]:
    try:
        yield from body.iter_chunks(1 << 20)
    except FlexibleChecksumError as error:
        raise ObjectDamaged from error
    except BotoCoreError as error:
        raise ObjectStoreUnavailable from error
    finally:
        body.close()
