"""締めや確定の前の検査の、結果の形。どのサービスも使う。"""

from dataclasses import dataclass, field
from typing import Literal

from service_platform.api import Output

Status = Literal["OK", "BLOCKER", "NOTICE"]


class CheckItem(Output):
    """1 つの条件。BLOCKER があると締められない。NOTICE は、示すだけで締めを妨げない。"""

    code: str
    name: str
    status: Status
    count: int
    message: str
    # 直す画面のパス
    link: str | None


@dataclass
class Checks:
    """検査の結果を集める。"""

    items: list[CheckItem] = field(default_factory=list)

    def add(
        self,
        code: str,
        name: str,
        count: int,
        message: str,
        link: str | None = None,
        *,
        passed: str = "問題なし",
        is_notice: bool = False,
    ) -> None:
        status: Status = "OK" if count == 0 else "NOTICE" if is_notice else "BLOCKER"
        self.items.append(
            CheckItem(
                code=code,
                name=name,
                status=status,
                count=count,
                message=message if count else passed,
                link=link if count else None,
            )
        )

    @property
    def blockers(self) -> list[CheckItem]:
        return [x for x in self.items if x.status == "BLOCKER"]

    def ordered(self) -> list[CheckItem]:
        """直すものから順に並べる。"""
        return sorted(self.items, key=lambda x: ("BLOCKER", "NOTICE", "OK").index(x.status))
