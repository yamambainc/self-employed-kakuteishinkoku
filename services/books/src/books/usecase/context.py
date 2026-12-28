"""1 つのトランザクションの中で、操作に渡すもの。"""

from dataclasses import dataclass, field

from service_platform.commands import ActorContext

from books.store import schema
from books.store.tax import DatabaseRules


@dataclass(frozen=True)
class Context(ActorContext):
    audit_log = schema.audit_log
    # 同じ値を何度も読まないように、操作の間で使い回す
    rules: DatabaseRules = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "rules", DatabaseRules(self.connection))

    def acting_as(self, actor: str) -> Context:
        """同じトランザクションの、別の主体の操作。"""
        found = Context(self.connection, actor)
        object.__setattr__(found, "rules", self.rules)
        return found
