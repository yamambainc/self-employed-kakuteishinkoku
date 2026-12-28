"""未決済の負債の型。"""

from datetime import date

from service_platform.api import Output


class OpenLiability(Output):
    """計上した仕訳行と、その残り。"""

    line_id: str
    entry_id: str
    entry_no: int
    entry_date: date
    description: str
    account_code: str
    account_name: str
    partner_id: str | None
    partner_name: str | None
    amount: int
    remaining_amount: int


class OpenLiabilityList(Output):
    items: list[OpenLiability]
