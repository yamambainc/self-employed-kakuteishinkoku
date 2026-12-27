"""Alembic の実行環境。接続は service_platform.migration が渡す。"""

from alembic import context
from filing.store.schema import metadata

context.configure(
    connection=context.config.attributes["connection"],
    target_metadata=metadata,
    # 更新の全体を、呼び出し側の 1 つのトランザクションで行う
    transactional_ddl=False,
    render_as_batch=False,
)
context.run_migrations()
