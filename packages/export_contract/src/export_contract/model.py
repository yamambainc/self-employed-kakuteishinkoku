"""サービスが渡す tar の、ファイルごとの情報と、最後に付ける一覧。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

# tar の最後のファイル。どちらかが無ければ、途中で切れている
PART = "part.json"
FAILURE = "failure.json"

Service = Literal["books", "filing"]
# TABLE は、出力するときに作る一覧。復元には使わない
Role = Literal["DATABASE", "MONTHLY", "DOCUMENT", "TABLE"]
Reason = Literal["MISSING", "DAMAGED"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class File(Model):
    """ZIP に入れるファイル 1 つ。"""

    # サービスの中で、同じファイルを指し続ける名前。証憑の ID、バックアップの名前、一覧のパス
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
    # 元のファイルも無いことを、利用者が確かめた日時。UTC
    lost_at: str | None = None
    # 結び付く仕訳や申告情報
    links: tuple[str, ...] = ()
    # データベースだけ
    schema_revision: str | None = None


class Excluded(Model):
    """壊れているか、保管場所に無いファイル。"""

    file: File
    reason: Reason


class Request(Model):
    # 壊れていたら、除いて続けてよいファイルの key
    allowed: tuple[str, ...] = ()


class Check(Model):
    """出力の前に分かること。壊れたファイルは、読むまで分からない。"""

    service: Service
    file_count: int
    byte_size: int
    problems: tuple[Excluded, ...]


class Part(Model):
    """1 つのサービスの分の全体。"""

    service: Service
    # データベースを写し始める直前の日時。UTC
    created_at: str
    files: tuple[File, ...]
    excluded: tuple[Excluded, ...]
    # 入っていないものなど、README.txt に書くこと
    notes: tuple[str, ...]


class Failure(Model):
    # 利用者に見せる理由
    title: str
    problems: tuple[Excluded, ...] = ()
