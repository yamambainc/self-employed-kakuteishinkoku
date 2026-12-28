"""サービスが渡す tar の、ファイルごとの情報と、最後に付ける一覧。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

# tar の最後のファイル。どちらかが無ければ、途中で切れている
PART = "part.json"
FAILURE = "failure.json"

Service = Literal["books", "filing"]
Role = Literal["DATABASE", "MONTHLY", "DOCUMENT"]
Reason = Literal["MISSING", "DAMAGED"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class File(_Model):
    """ZIP に入れるファイル 1 つ。"""

    # サービスの中で、同じファイルを指し続ける名前。証憑の ID か、バックアップの名前
    key: str
    role: Role
    # ZIP の中のパス
    path: str
    sha256: str
    byte_size: int
    # ファイルを作った日時か、登録した日時。UTC
    created_at: str
    # 利用者に見せる種類
    label: str
    # 証憑だけ
    object_key: str | None = None
    file_name: str | None = None
    transaction_date: str | None = None
    amount: int | None = None
    counterparty: str | None = None
    is_paper_copy: bool = False
    void_reason: str | None = None
    # 結び付く仕訳や申告情報
    links: tuple[str, ...] = ()
    # データベースだけ
    schema_revision: str | None = None


class Excluded(_Model):
    """壊れているか、保管場所に無いファイル。"""

    file: File
    reason: Reason


class Request(_Model):
    # 壊れていたら、除いて続けてよいファイルの key
    allowed: tuple[str, ...] = ()


class Check(_Model):
    """出力の前に分かること。壊れたファイルは、読むまで分からない。"""

    service: Service
    file_count: int
    byte_size: int
    problems: tuple[Excluded, ...]


class Part(_Model):
    """1 つのサービスの分の全体。"""

    service: Service
    # データベースを写し始める直前の日時。UTC
    created_at: str
    files: tuple[File, ...]
    excluded: tuple[Excluded, ...]
    # 入っていないものなど、README.txt に書くこと
    notes: tuple[str, ...]


class Failure(_Model):
    # 利用者に見せる理由
    title: str
    problems: tuple[Excluded, ...] = ()
