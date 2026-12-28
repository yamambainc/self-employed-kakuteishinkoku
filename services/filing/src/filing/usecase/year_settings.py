"""年分の設定の変更。"""

import json

from service_platform.problems import conflict
from sqlalchemy import select

from filing.store import schema
from filing.types.years import FilingYear, YearSettings
from filing.usecase import confirmations
from filing.usecase.context import Context
from filing.usecase.years import get_year, open_year, write_kinds


def update_settings(ctx: Context, year: int, settings: YearSettings) -> FilingYear:
    before = open_year(ctx, year).settings
    i, s = schema.filing_input, schema.filing_year_setting
    used = {
        json.loads(content)["kind"]
        for content in ctx.connection.execute(
            select(i.c.content_json).where(i.c.year == year, i.c.type == "OTHER_INCOME")
        ).scalars()
    }
    if left := used - set(settings.income_kinds):
        raise conflict(
            "income_kind_in_use",
            "登録してある所得の種類は外せません。先に、申告情報の所得を消してください",
            kinds=sorted(left),
        )
    ctx.connection.execute(
        s.update().where(s.c.year == year).values(electronic_books=settings.electronic_books)
    )
    write_kinds(ctx, year, settings.income_kinds)
    ctx.audit(
        "filing_year_setting",
        str(year),
        "UPDATE",
        before.model_dump(mode="json"),
        settings.model_dump(mode="json"),
    )
    if before.electronic_books != settings.electronic_books:
        confirmations.invalidate(ctx, year, {"ELECTRONIC_BOOKS_KEPT", "ELECTRONIC_BOOKS_NOTICE"})
    return get_year(ctx, year)
