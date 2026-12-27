"""年分と設定、最初の年分の期首残高。"""

from datetime import date
from typing import Any, Literal, Self

from pydantic import Field, model_validator
from service_platform.api import Input, Output
from service_platform.problems import Problem, conflict, not_found, unprocessable
from sqlalchemy import Row, func, select

from books.store import schema, tax
from books.usecase.context import Context
from books.usecase.values import MAX_AMOUNT

ReturnType = Literal["BLUE", "WHITE"]
ConsumptionTaxMethod = Literal["EXEMPT", "SIMPLIFIED", "STANDARD"]


class Settings(Input):
    return_type: ReturnType
    consumption_tax_method: ConsumptionTaxMethod
    consumption_tax_special_code: str | None = None
    taxable_from: date | None = Field(default=None, strict=False)
    base_period_sales_amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    specified_period_sales_amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    interim_national_amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    interim_local_amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    simplified_category: str | None = None
    tax_accounting: Literal["INCLUDED", "EXCLUDED"] = "INCLUDED"
    invoice_registration_no: str | None = Field(default=None, pattern=r"^T[0-9]{13}$")
    invoice_registered_on: date | None = Field(default=None, strict=False)
    # 課税事業者選択届出書の効力がある
    has_taxable_election: bool = False
    # 調整対象固定資産を買ったことなどで、免税事業者になれない
    is_exemption_restricted: bool = False
    # 特定期間の給与等の支払額。課税売上高の代わりに判定に使える
    specified_period_salary_amount: int | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    # 税込経理で、納付する消費税をどの年の経費にするか
    tax_accrued_in: Literal["THIS_YEAR", "NEXT_YEAR"] = "THIS_YEAR"


class YearInput(Input):
    """最初の年分では settings と book_start_date を必須とする。次からは直前の年分を写す。"""

    year: int = Field(ge=2025, le=2100)
    settings: Settings | None = None
    book_start_date: date | None = Field(default=None, strict=False)
    is_opening_year: bool = False

    @model_validator(mode="after")
    def _starts_in_year(self) -> Self:
        if self.book_start_date and self.book_start_date.year != self.year:
            raise ValueError("帳簿の開始日は、その年の日にしてください")
        is_first_day = self.book_start_date in (None, date(self.year, 1, 1))
        if not is_first_day and not self.is_opening_year:
            raise ValueError("開業した年のほかは、帳簿の開始日を 1 月 1 日にしてください")
        return self


class FiscalYear(Output):
    year: int
    state: Literal["OPEN", "CLOSED"]
    book_start_date: date
    is_opening_year: bool
    closed_business_on: date | None
    is_first: bool
    settings: Settings


class FiscalYearList(Output):
    items: list[FiscalYear]


_FLAGS = ("has_taxable_election", "is_exemption_restricted")


def list_years(ctx: Context) -> FiscalYearList:
    y, s = schema.fiscal_year, schema.fiscal_year_setting
    rows = ctx.connection.execute(select(y, s).join(s, s.c.year == y.c.year).order_by(y.c.year))
    items = [_year(row, is_first=i == 0) for i, row in enumerate(rows)]
    return FiscalYearList(items=items)


def get_year(ctx: Context, year: int) -> FiscalYear:
    for item in list_years(ctx).items:
        if item.year == year:
            return item
    raise not_found("年分")


def first_book_day(ctx: Context) -> date:
    y = schema.fiscal_year
    found = ctx.connection.execute(select(func.min(y.c.book_start_date))).scalar()
    if found is None:
        raise unprocessable("year_not_found", "先に、最初の年分を作成してください")
    return date.fromisoformat(found)


def _year(row: Row[tuple[object, ...]], *, is_first: bool) -> FiscalYear:
    values = row._mapping
    settings = {name: values[name] for name in Settings.model_fields}
    settings |= {name: bool(values[name]) for name in _FLAGS}
    return FiscalYear(
        year=values[schema.fiscal_year.c.year],
        state=values["state"],
        book_start_date=values["book_start_date"],
        is_opening_year=bool(values["is_opening_year"]),
        closed_business_on=values["closed_business_on"],
        is_first=is_first,
        settings=Settings.model_validate(settings),
    )


def create_year(ctx: Context, data: YearInput) -> FiscalYear:
    c, t = ctx.connection, schema.fiscal_year
    last = c.execute(select(func.max(t.c.year))).scalar()
    if last is None:
        if data.settings is None or data.book_start_date is None:
            raise unprocessable(
                "invalid_setting",
                "最初の年分には、設定と帳簿の開始日が要ります",
                [("/settings", "必須です"), ("/book_start_date", "必須です")],
            )
        settings, start = data.settings, data.book_start_date
    else:
        if data.year <= last:
            raise conflict("year_exists", "この年分は作成済みか、最初の年分より前です")
        if data.year != last + 1:
            raise unprocessable("year_not_consecutive", f"先に {last + 1} 年分を作成してください")
        copied = get_year(ctx, last).settings.model_copy(
            # 年分ごとに変わる額は写さない
            update={
                "interim_national_amount": None,
                "interim_local_amount": None,
                "base_period_sales_amount": None,
                "specified_period_sales_amount": None,
                "specified_period_salary_amount": None,
                "is_exemption_restricted": False,
            }
        )
        settings, start = data.settings or _next_year(ctx, copied, data.year), date(data.year, 1, 1)
    _check_settings(ctx, settings, data.year)
    c.execute(
        t.insert().values(
            year=data.year,
            state="OPEN",
            book_start_date=start.isoformat(),
            is_opening_year=int(data.is_opening_year and last is None),
        )
    )
    c.execute(schema.fiscal_year_setting.insert().values(year=data.year, **_values(settings)))
    return get_year(ctx, data.year)


def _next_year(ctx: Context, settings: Settings, year: int) -> Settings:
    """年分で変わる値を、次の年分に合わせる。"""
    values: dict[str, object] = {}
    if settings.taxable_from is not None:
        values["taxable_from"] = date(year, 1, 1)
    if settings.consumption_tax_special_code not in tax.special_codes(ctx.connection, year):
        values["consumption_tax_special_code"] = None
    return settings.model_copy(update=values)


class YearPatch(Input):
    """廃業した日。空にすると、廃業を取り消す。"""

    closed_business_on: date | None = Field(strict=False)


def update_year(ctx: Context, year: int, patch: YearPatch) -> FiscalYear:
    before = get_year(ctx, year)
    if before.state == "CLOSED":
        raise year_closed(year)
    day = patch.closed_business_on
    if day and (day.year != year or day < before.book_start_date):
        raise unprocessable(
            "invalid_setting",
            "廃業した日が正しくありません",
            [("/closed_business_on", "その年分の、帳簿の開始日以後の日にしてください")],
        )
    if day and any(y.year > year for y in list_years(ctx).items):
        raise conflict("later_year_exists", "後の年分を作成しています")
    t = schema.fiscal_year
    values = {"closed_business_on": day.isoformat() if day else None}
    ctx.connection.execute(t.update().where(t.c.year == year).values(**values))
    old = before.closed_business_on
    ctx.audit(
        "fiscal_year",
        str(year),
        "UPDATE",
        {"closed_business_on": old.isoformat() if old else None},
        values,
    )
    return get_year(ctx, year)


def update_settings(ctx: Context, year: int, settings: Settings) -> FiscalYear:
    before = get_year(ctx, year)
    if before.state == "CLOSED":
        raise year_closed(year)
    _check_settings(ctx, settings, year)
    values = _values(settings)
    t = schema.fiscal_year_setting
    ctx.connection.execute(t.update().where(t.c.year == year).values(**values))
    ctx.audit(
        "fiscal_year_setting", str(year), "UPDATE", before.settings.model_dump(mode="json"), values
    )
    return get_year(ctx, year)


def _values(settings: Settings) -> dict[str, Any]:
    values = settings.model_dump(mode="json")
    values |= {name: int(values[name]) for name in _FLAGS}
    return values


def _check_settings(ctx: Context, settings: Settings, year: int) -> None:
    errors = []
    exempt = settings.consumption_tax_method == "EXEMPT"
    if not exempt and settings.taxable_from is None:
        errors.append(("/taxable_from", "課税事業者の年は、課税事業者になった日が要ります"))
    if settings.taxable_from and settings.taxable_from.year != year:
        errors.append(("/taxable_from", "その年の日にしてください"))
    special = settings.consumption_tax_special_code
    if special and exempt:
        errors.append(("/consumption_tax_special_code", "免税の年は選べません"))
    elif special and special not in tax.special_codes(ctx.connection, year):
        errors.append(("/consumption_tax_special_code", "この年分に使える特例ではありません"))
    category = settings.simplified_category
    if category and category not in tax.simplified_categories(ctx.connection, year):
        errors.append(("/simplified_category", "事業区分を選んでください"))
    if exempt and settings.tax_accounting == "EXCLUDED":
        errors.append(("/tax_accounting", "免税の年は、税込経理だけを使えます"))
    if settings.tax_accounting == "EXCLUDED" and settings.tax_accrued_in == "NEXT_YEAR":
        errors.append(("/tax_accrued_in", "税抜経理では、その年に計上します"))
    if exempt and settings.has_taxable_election:
        errors.append(("/has_taxable_election", "届出の効力がある年は、課税事業者になります"))
    if exempt and settings.is_exemption_restricted:
        errors.append(("/is_exemption_restricted", "免税事業者になれない年です"))
    if errors:
        raise unprocessable("invalid_setting", "設定の組み合わせが正しくありません", errors)


def year_closed(year: int) -> Problem:
    return conflict("year_closed", f"{year} 年分は締められています")
