"""手続と帳票の版の組。形の決まりは docs/design/filing/output/etax-schema.md に書く。"""

import hashlib
from datetime import date
from functools import cache
from pathlib import Path
from typing import Annotated, Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

DIRECTORY: Final = Path(__file__).parent / "procedures"

type Kind = Literal["income-tax", "consumption-tax"]
type ClosingForm = Literal["GENERAL", "SIMPLIFIED"]
KINDS: Final[tuple[Kind, ...]] = ("income-tax", "consumption-tax")


class Procedure(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    version: str
    name: str
    # 手続のスキーマの場所。先頭のフォルダーの名前が、名前空間の終わりになる
    schema_path: Annotated[str, Field(alias="schema")]
    # 消費税だけ。決算の消費税の申告書の種類
    closing_form: ClosingForm | None = None
    forms: dict[str, int]
    year_from: int
    year_to: int
    # 国税庁が受け付ける期間。終わりが決まっていなければ空
    accepted_from: date
    accepted_to: date | None
    # スキーマの場所と SHA-256
    files: dict[str, Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]]

    @property
    def namespace(self) -> str:
        return self.schema_path.split("/", maxsplit=1)[0]

    @property
    def directory(self) -> str:
        """取り込んだスキーマを置くフォルダーの名前。中身の一覧が変わると変わる。"""
        listed = "\n".join(f"{path} {sha256}" for path, sha256 in sorted(self.files.items()))
        return f"{self.id}-{self.version}-{hashlib.sha256(listed.encode()).hexdigest()[:12]}"


@cache
def load() -> dict[Kind, tuple[Procedure, ...]]:
    return {
        kind: tuple(
            Procedure.model_validate(item)
            for item in yaml.safe_load((DIRECTORY / f"{kind}.yaml").read_text("utf8"))
        )
        for kind in KINDS
    }


def find(
    kind: Kind, year: int, today: date, closing_form: ClosingForm | None = None
) -> Procedure | None:
    """使う組。受付の開始前なら、最初の組とする。"""
    items = sorted(
        (
            p
            for p in load()[kind]
            if p.year_from <= year <= p.year_to and p.closing_form == closing_form
        ),
        key=lambda p: p.accepted_from,
    )
    if items and today < items[0].accepted_from:
        return items[0]
    return next(
        (
            p
            for p in reversed(items)
            if p.accepted_from <= today and (p.accepted_to is None or today <= p.accepted_to)
        ),
        None,
    )


def installed(root: Path, procedure: Procedure) -> Path | None:
    """取り込んだスキーマの場所。照合を終えたものだけが、この名前で置かれる。"""
    path = root / procedure.directory
    return path if path.is_dir() else None
