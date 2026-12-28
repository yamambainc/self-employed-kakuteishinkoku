"""年分の設定の変更。"""

from service_platform.problems import conflict

from filing.store import inputs
from filing.store import years as store
from filing.types.inputs import OtherIncomeInput
from filing.types.years import FilingYear, YearSettings
from filing.usecase import confirmations
from filing.usecase.context import Context
from filing.usecase.years import get_year, open_year


def update_settings(ctx: Context, year: int, settings: YearSettings) -> FilingYear:
    before = open_year(ctx, year).settings
    used = {
        x.input.kind
        for x in inputs.registered(ctx.connection, year)
        if isinstance(x.input, OtherIncomeInput)
    }
    if left := used - set(settings.income_kinds):
        raise conflict(
            "income_kind_in_use",
            "登録してある所得の種類は外せません。先に、申告情報の所得を消してください",
            kinds=sorted(left),
        )
    store.update_settings(ctx.connection, year, settings)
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
