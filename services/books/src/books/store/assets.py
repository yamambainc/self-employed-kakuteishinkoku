"""固定資産の台帳、償却の結果、除却と売却の記録。"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, Connection, Row, func, select

from books.domain import depreciation as calc
from books.store import schema
from books.types.assets import (
    AssetFields,
    Disposal,
    DisposalInput,
    FixedAsset,
    OptionalAmount,
    UsagePeriod,
    YearDepreciation,
)
from books.types.journal import EntryRef


@dataclass(frozen=True)
class AcquisitionLine:
    """1 つの仕訳の、1 つの科目に計上した取得の額。"""

    entry_id: str
    account_code: str
    account_name: str
    amount: int


# 台帳


def registered(connection: Connection) -> list[FixedAsset]:
    """取り消した資産を除く、すべての資産。使い始めた順。"""
    return _load(connection, schema.fixed_asset.c.voided_at.is_(None))


def find(connection: Connection, asset_id: str) -> FixedAsset | None:
    """取り消した資産も返す。"""
    found = _load(connection, schema.fixed_asset.c.id == asset_id)
    return found[0] if found else None


def _load(connection: Connection, *where: ColumnElement[bool]) -> list[FixedAsset]:
    a, n = schema.fixed_asset, schema.account
    rows = connection.execute(
        select(a, n.c.name.label("account_name"))
        .join(n, n.c.code == a.c.account_code)
        .where(*where)
        .order_by(a.c.service_started_on, a.c.id)
    ).all()
    ids = [r.id for r in rows]
    entry_ids = {r.acquisition_entry_id for r in rows if r.acquisition_entry_id}

    usages: dict[str, list[UsagePeriod]] = defaultdict(list)
    u = schema.fixed_asset_usage
    for r in connection.execute(select(u).where(u.c.asset_id.in_(ids)).order_by(u.c.valid_from)):
        usages[r.asset_id].append(
            UsagePeriod(
                business_num=r.business_num,
                business_den=r.business_den,
                valid_from=r.valid_from,
                valid_to=r.valid_to,
            )
        )
    optional: dict[str, list[OptionalAmount]] = defaultdict(list)
    o = schema.fixed_asset_optional_amount
    for r in connection.execute(select(o).where(o.c.asset_id.in_(ids)).order_by(o.c.year)):
        optional[r.asset_id].append(OptionalAmount(year=r.year, amount=r.amount))

    d, x = schema.fixed_asset_disposal, schema.fixed_asset_disposal_entry
    disposals = {
        r.asset_id: r
        for r in connection.execute(select(d).where(d.c.asset_id.in_(ids), d.c.voided_at.is_(None)))
    }
    disposal_entries: dict[str, list[str]] = defaultdict(list)
    for r in connection.execute(
        select(x).where(x.c.disposal_id.in_([r.id for r in disposals.values()]))
    ):
        disposal_entries[r.disposal_id].append(r.journal_entry_id)
        entry_ids.add(r.journal_entry_id)

    p, y = schema.depreciation, schema.fiscal_year
    history: dict[str, list[Row[Any]]] = defaultdict(list)
    for r in connection.execute(
        select(p, y.c.state)
        .join(y, y.c.year == p.c.year)
        .where(p.c.asset_id.in_(ids))
        .order_by(p.c.year)
    ):
        history[r.asset_id].append(r)
        if r.journal_entry_id:
            entry_ids.add(r.journal_entry_id)
    e = schema.journal_entry
    refs = {
        r.id: EntryRef(id=r.id, entry_no=r.entry_no)
        for r in connection.execute(select(e.c.id, e.c.entry_no).where(e.c.id.in_(list(entry_ids))))
    }

    names = set(AssetFields.model_fields) - {"usages", "optional_amounts"}
    result = []
    for r in rows:
        values = {n: r._mapping[n] for n in names}
        for flag in ("is_rental", "is_short_lived", "is_converted"):
            values[flag] = bool(values[flag])
        disposal = disposals.get(r.id)
        result.append(
            FixedAsset(
                **values,
                id=r.id,
                account_name=r.account_name,
                private_use_reduction_amount=r.private_use_reduction_amount,
                usages=usages[r.id],
                optional_amounts=optional[r.id],
                acquisition_entry=refs.get(r.acquisition_entry_id),
                history=[
                    YearDepreciation(
                        year=h.year,
                        opening_book_amount=h.opening_book_amount,
                        months=h.months,
                        depreciation_amount=h.depreciation_amount,
                        business_num=h.business_num,
                        business_den=h.business_den,
                        expense_amount=h.expense_amount,
                        closing_book_amount=h.closing_book_amount,
                        steps=[],
                        entry=refs.get(h.journal_entry_id),
                    )
                    for h in history[r.id]
                ],
                disposal=Disposal(
                    kind=disposal.kind,
                    disposed_on=disposal.disposed_on,
                    proceeds_amount=disposal.proceeds_amount,
                    insurance_amount=disposal.insurance_amount,
                    expense_amount=disposal.expense_amount,
                    entries=sorted(
                        (refs[i] for i in disposal_entries[disposal.id]),
                        key=lambda ref: ref.entry_no,
                    ),
                )
                if disposal
                else None,
                is_fixed=any(h.state == "CLOSED" for h in history[r.id]),
                voided_at=r.voided_at,
            )
        )
    return result


def used_accounts(connection: Connection) -> set[str]:
    """台帳で使っている科目。取り消した資産の科目も含む。"""
    f = schema.fixed_asset
    return set(connection.execute(select(f.c.account_code)).scalars())


def special_cost(connection: Connection, year: int, except_id: str | None = None) -> int:
    """year に使い始め、少額減価償却資産の特例を使う資産の、取得価額の合計。取り消した資産を除く。"""
    f = schema.fixed_asset
    total = connection.execute(
        select(func.coalesce(func.sum(f.c.acquisition_amount), 0)).where(
            f.c.voided_at.is_(None),
            f.c.treatment == "SMALL_ASSET_SPECIAL",
            func.substr(f.c.service_started_on, 1, 4) == str(year),
            f.c.id != (except_id or ""),
        )
    ).scalar_one()
    return int(total)


def cost_of_entry(
    connection: Connection, entry_id: str, account_code: str, except_id: str | None = None
) -> int:
    """取得の仕訳に結び付いた、その科目の資産の、取得価額の合計。取り消した資産を除く。"""
    f = schema.fixed_asset
    total = connection.execute(
        select(func.coalesce(func.sum(f.c.acquisition_amount), 0)).where(
            f.c.acquisition_entry_id == entry_id,
            f.c.account_code == account_code,
            f.c.voided_at.is_(None),
            f.c.id != (except_id or ""),
        )
    ).scalar_one()
    return int(total)


def unregistered_acquisitions(
    connection: Connection, report_lines: Iterable[str], account_codes: Iterable[str]
) -> list[AcquisitionLine]:
    """台帳に結び付いていない、固定資産の科目の借方。仕訳と科目ごとに合計する。

    決算書の行か科目で対象を選ぶ。期首残高の仕訳、決算の仕訳、反対仕訳と、打ち消した仕訳を除く。
    """
    x, a, f = schema.posted_line, schema.account, schema.fixed_asset
    r = schema.journal_entry.alias()
    linked = select(f.c.acquisition_entry_id).where(
        f.c.voided_at.is_(None), f.c.acquisition_entry_id.is_not(None)
    )
    rows = connection.execute(
        select(
            x.c.entry_id,
            x.c.account_code,
            a.c.name.label("account_name"),
            func.sum(x.c.amount).label("amount"),
        )
        .join(a, a.c.code == x.c.account_code)
        .outerjoin(r, r.c.reverses_entry_id == x.c.entry_id)
        .where(
            a.c.report_line.in_(list(report_lines)) | a.c.code.in_(list(account_codes)),
            x.c.side == "DEBIT",
            x.c.kind == "NORMAL",
            r.c.id.is_(None),
            x.c.entry_id.not_in(linked),
        )
        .group_by(x.c.entry_id, x.c.account_code)
        .order_by(func.min(x.c.entry_date), func.min(x.c.entry_no))
    ).all()
    return [AcquisitionLine(r.entry_id, r.account_code, r.account_name, r.amount) for r in rows]


def insert(
    connection: Connection,
    asset_id: str,
    data: AssetFields,
    *,
    acquisition_entry_id: str | None,
    private_use_reduction: int,
    created_at: str,
    actor: str,
) -> None:
    values = {
        **_values(data),
        "acquisition_entry_id": acquisition_entry_id,
        "private_use_reduction_amount": private_use_reduction,
    }
    connection.execute(
        schema.fixed_asset.insert().values(
            id=asset_id, created_at=created_at, actor=actor, **values
        )
    )


def update(
    connection: Connection,
    asset_id: str,
    data: AssetFields,
    *,
    acquisition_entry_id: str | None,
    private_use_reduction: int,
) -> None:
    values = {
        **_values(data),
        "acquisition_entry_id": acquisition_entry_id,
        "private_use_reduction_amount": private_use_reduction,
    }
    f = schema.fixed_asset
    connection.execute(f.update().where(f.c.id == asset_id).values(**values))


def _values(data: AssetFields) -> dict[str, Any]:
    values = data.model_dump(mode="json", exclude={"usages", "optional_amounts"})
    for flag in ("is_rental", "is_short_lived", "is_converted"):
        values[flag] = int(values[flag])
    return values


def void(connection: Connection, asset_id: str, *, voided_at: str, reason: str) -> None:
    f = schema.fixed_asset
    connection.execute(
        f.update().where(f.c.id == asset_id).values(voided_at=voided_at, void_reason=reason)
    )


def replace_usages(
    connection: Connection, asset_id: str, usages: Iterable[tuple[str, UsagePeriod]]
) -> None:
    """事業で使う割合を、ID と期間の組で置き換える。"""
    u = schema.fixed_asset_usage
    connection.execute(u.delete().where(u.c.asset_id == asset_id))
    for usage_id, usage in usages:
        connection.execute(
            u.insert().values(id=usage_id, asset_id=asset_id, **usage.model_dump(mode="json"))
        )


def optional_amounts(connection: Connection, asset_id: str) -> dict[int, int]:
    """年分ごとの、利用者が決めた償却の額。"""
    o = schema.fixed_asset_optional_amount
    return {r.year: r.amount for r in connection.execute(select(o).where(o.c.asset_id == asset_id))}


def set_optional_amount(
    connection: Connection, asset_id: str, year: int, amount: int | None
) -> None:
    """amount が無ければ、その年分の額を消す。"""
    o = schema.fixed_asset_optional_amount
    connection.execute(o.delete().where(o.c.asset_id == asset_id, o.c.year == year))
    if amount is not None:
        connection.execute(o.insert().values(asset_id=asset_id, year=year, amount=amount))


# 償却の結果


def previous_result(connection: Connection, asset_id: str, year: int) -> calc.PreviousResult | None:
    """year より前の、最後に計上した償却の結果。"""
    p = schema.depreciation
    row = connection.execute(
        select(p)
        .where(p.c.asset_id == asset_id, p.c.year < year)
        .order_by(p.c.year.desc())
        .limit(1)
    ).one_or_none()
    return (
        calc.PreviousResult(row.year, row.closing_book_amount, row.revised_cost_amount)
        if row
        else None
    )


def saved_results(connection: Connection, year: int) -> dict[str, dict[str, Any]]:
    """資産の ID ごとの、計上した償却の結果の列。"""
    p = schema.depreciation
    return {
        r.asset_id: dict(r._mapping) for r in connection.execute(select(p).where(p.c.year == year))
    }


def insert_result(
    connection: Connection, asset_id: str, entry_id: str | None, result: calc.YearResult
) -> None:
    connection.execute(
        schema.depreciation.insert().values(
            asset_id=asset_id,
            year=result.year,
            journal_entry_id=entry_id,
            **result_columns(result),
        )
    )


def delete_results_of_year(connection: Connection, year: int) -> None:
    p = schema.depreciation
    connection.execute(p.delete().where(p.c.year == year))


def delete_results_of_asset(connection: Connection, asset_id: str, year: int | None = None) -> None:
    """year を省くと、すべての年分を消す。"""
    p = schema.depreciation
    condition = p.c.asset_id == asset_id
    if year is not None:
        condition &= p.c.year == year
    connection.execute(p.delete().where(condition))


def result_columns(result: calc.YearResult) -> dict[str, Any]:
    return {
        "opening_book_amount": result.opening_book,
        "base_amount": result.base,
        "rate_num": result.rate.num if result.rate else None,
        "rate_den": result.rate.den if result.rate else None,
        "tax_rule_set_id": result.rate_rule_set_id,
        "revised_cost_amount": result.revised_cost,
        "guarantee_amount": result.guarantee,
        "months": result.months,
        "depreciation_amount": result.depreciation,
        "business_num": result.business_ratio.num,
        "business_den": result.business_ratio.den,
        "expense_amount": result.expense,
        "closing_book_amount": result.closing_book,
    }


# 除却、売却、転用


def insert_disposal(
    connection: Connection,
    disposal_id: str,
    asset_id: str,
    data: DisposalInput,
    *,
    created_at: str,
    actor: str,
) -> None:
    connection.execute(
        schema.fixed_asset_disposal.insert().values(
            id=disposal_id,
            asset_id=asset_id,
            kind=data.kind,
            disposed_on=data.disposed_on.isoformat(),
            proceeds_amount=data.proceeds_amount,
            insurance_amount=data.insurance_amount,
            expense_amount=data.expense_amount,
            created_at=created_at,
            actor=actor,
        )
    )


def insert_disposal_entry(connection: Connection, disposal_id: str, entry_id: str) -> None:
    connection.execute(
        schema.fixed_asset_disposal_entry.insert().values(
            journal_entry_id=entry_id, disposal_id=disposal_id
        )
    )


def void_disposal(connection: Connection, asset_id: str, *, voided_at: str, reason: str) -> None:
    d = schema.fixed_asset_disposal
    connection.execute(
        d.update()
        .where(d.c.asset_id == asset_id, d.c.voided_at.is_(None))
        .values(voided_at=voided_at, void_reason=reason)
    )
