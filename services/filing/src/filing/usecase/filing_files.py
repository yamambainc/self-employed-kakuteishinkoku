"""申告を確定した後の、控え、e-Tax のデータ、バックアップの保存。"""

import logging

from filing.usecase import etax, reports
from filing.usecase.context import Context
from filing.usecase.resources import Resources

logger = logging.getLogger(__name__)


def save(resources: Resources, actor: str, year: int) -> None:
    """失敗しても確定は有効で、画面からやり直せる。"""
    for name, run in (
        ("reports", lambda: reports.save(resources, actor, year)),
        # スキーマを取り込んでいなければ、ここで止まる。画面が案内する
        ("etax data", lambda: etax.save(resources, actor, year, "income-tax")),
        ("consumption tax data", lambda: _save_consumption_tax(resources, actor, year)),
        (
            "backup",
            lambda: resources.backups.create(
                resources.database.path, resources.store, resources.backups.unused_name()
            ),
        ),
    ):
        try:
            run()
        except Exception as error:
            logger.warning("%s are not saved: %s", name, type(error).__name__)


def _save_consumption_tax(resources: Resources, actor: str, year: int) -> None:
    with resources.database.read() as connection:
        if not reports.has_consumption_tax(Context(connection, actor), year):
            return
    etax.save(resources, actor, year, "consumption-tax")
