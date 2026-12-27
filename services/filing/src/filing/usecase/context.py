"""1 つのトランザクションの中で、操作に渡すもの。"""

from service_platform.commands import ActorContext

from filing.store import schema


class Context(ActorContext):
    audit_log = schema.audit_log
