"""除却、売却、家事への転用で作る仕訳。割り切れない割合と額で、行と税区分のすべてを確かめる。"""

from typing import Any

import pytest
from arithmetic import Ratio
from books.domain.asset_disposal import Accounts, Disposal, Kind, entries
from conftest import SETTINGS, Api
from hypothesis import given
from hypothesis import strategies as st

EXCLUDED = {
    "consumption_tax_method": "STANDARD",
    "tax_accounting": "EXCLUDED",
    "taxable_from": "2026-01-01",
}
LUMP_SUM = {"treatment": "LUMP_SUM_3Y", "useful_life_years": None}
REGULAR = {"treatment": "STRAIGHT_LINE", "useful_life_years": 4}
THIRD, NONE = (1, 3), (0, 1)
CASES: dict[str, tuple[Any, ...]] = {
    "売却": (
        REGULAR,
        THIRD,
        None,
        {"kind": "SOLD", "proceeds_amount": 100001, "expense_amount": 5501},
        [
            (
                "売却した資産の帳簿価額 作業机",
                [("DEBIT", "owner_draw", 152291, None), ("CREDIT", "tools", 152291, None)],
            ),
            (
                "売却 作業机",
                [
                    ("DEBIT", "cash", 100001, None),
                    ("CREDIT", "owner_contribution", 33333, "sale_taxable_standard"),
                    ("CREDIT", "owner_contribution", 66668, None),
                ],
            ),
            (
                "売却の費用 作業机",
                [
                    ("DEBIT", "owner_draw", 1833, "purchase_taxable_standard"),
                    ("DEBIT", "owner_draw", 3668, None),
                    ("CREDIT", "cash", 5501, None),
                ],
            ),
        ],
    ),
    "売却、税抜経理": (
        REGULAR,
        THIRD,
        EXCLUDED,
        {"kind": "SOLD", "proceeds_amount": 100001, "expense_amount": 5501},
        [
            (
                "売却した資産の帳簿価額 作業机",
                [("DEBIT", "owner_draw", 141216, None), ("CREDIT", "tools", 141216, None)],
            ),
            (
                "売却 作業机",
                [
                    ("DEBIT", "cash", 100001, None),
                    ("CREDIT", "owner_contribution", 30303, "sale_taxable_standard"),
                    ("CREDIT", "output_tax", 3030, None),
                    ("CREDIT", "owner_contribution", 66668, None),
                ],
            ),
            (
                "売却の費用 作業机",
                [
                    ("DEBIT", "owner_draw", 1700, "purchase_taxable_standard"),
                    ("DEBIT", "input_tax", 133, None),
                    ("DEBIT", "owner_draw", 3668, None),
                    ("CREDIT", "cash", 5501, None),
                ],
            ),
        ],
    ),
    "売却、一括償却資産": (
        LUMP_SUM,
        THIRD,
        None,
        {"kind": "SOLD", "proceeds_amount": 100001, "expense_amount": 5501},
        [
            (
                "売却 作業机",
                [
                    ("DEBIT", "cash", 100001, None),
                    ("CREDIT", "other_income", 33333, "sale_taxable_standard"),
                    ("CREDIT", "owner_contribution", 66668, None),
                ],
            ),
            (
                "売却の費用 作業机",
                [
                    ("DEBIT", "fees", 1833, "purchase_taxable_standard"),
                    ("DEBIT", "owner_draw", 3668, None),
                    ("CREDIT", "cash", 5501, None),
                ],
            ),
        ],
    ),
    "売却、家事だけ": (
        REGULAR,
        NONE,
        None,
        {"kind": "SOLD", "proceeds_amount": 100001, "expense_amount": 5501},
        [
            (
                "売却した資産の帳簿価額 作業机",
                [("DEBIT", "owner_draw", 152291, None), ("CREDIT", "tools", 152291, None)],
            ),
            (
                "売却 作業机",
                [("DEBIT", "cash", 100001, None), ("CREDIT", "owner_contribution", 100001, None)],
            ),
            (
                "売却の費用 作業机",
                [("DEBIT", "owner_draw", 5501, None), ("CREDIT", "cash", 5501, None)],
            ),
        ],
    ),
    "売却、代金も費用も無い": (
        REGULAR,
        THIRD,
        None,
        {"kind": "SOLD"},
        [
            (
                "売却した資産の帳簿価額 作業机",
                [("DEBIT", "owner_draw", 152291, None), ("CREDIT", "tools", 152291, None)],
            )
        ],
    ),
    "除却": (
        REGULAR,
        THIRD,
        None,
        {"kind": "RETIRED", "proceeds_amount": 10001, "insurance_amount": 2001},
        [
            (
                "除却 作業机",
                [
                    ("DEBIT", "cash", 12002, None),
                    ("DEBIT", "asset_retirement_loss", 46763, "purchase_out_of_scope"),
                    ("DEBIT", "owner_draw", 93526, None),
                    ("CREDIT", "tools", 3333, "sale_taxable_standard"),
                    ("CREDIT", "tools", 148958, None),
                ],
            )
        ],
    ),
    "除却、税抜経理": (
        REGULAR,
        THIRD,
        EXCLUDED,
        {"kind": "RETIRED", "proceeds_amount": 10001, "insurance_amount": 2001},
        [
            (
                "除却 作業机",
                [
                    ("DEBIT", "cash", 12002, None),
                    ("DEBIT", "asset_retirement_loss", 43172, "purchase_out_of_scope"),
                    ("DEBIT", "owner_draw", 86345, None),
                    ("CREDIT", "tools", 3030, "sale_taxable_standard"),
                    ("CREDIT", "output_tax", 303, None),
                    ("CREDIT", "tools", 138186, None),
                ],
            )
        ],
    ),
    "除却、受け取り無し": (
        REGULAR,
        THIRD,
        None,
        {"kind": "RETIRED"},
        [
            (
                "除却 作業机",
                [
                    ("DEBIT", "asset_retirement_loss", 50763, "purchase_out_of_scope"),
                    ("DEBIT", "owner_draw", 101528, None),
                    ("CREDIT", "tools", 152291, None),
                ],
            )
        ],
    ),
    "除却、一括償却資産": (LUMP_SUM, THIRD, None, {"kind": "RETIRED"}, []),
    "転用": (
        REGULAR,
        THIRD,
        None,
        {"kind": "PRIVATE_USE", "proceeds_amount": 60001},
        [
            (
                "家事への転用 作業机",
                [("DEBIT", "owner_draw", 152291, None), ("CREDIT", "tools", 152291, None)],
            ),
            (
                "家事への転用の時価 作業机",
                [
                    ("DEBIT", "owner_draw", 20000, None),
                    ("CREDIT", "owner_contribution", 20000, "sale_taxable_standard"),
                ],
            ),
        ],
    ),
    "転用、税抜経理": (
        REGULAR,
        THIRD,
        EXCLUDED,
        {"kind": "PRIVATE_USE", "proceeds_amount": 60001},
        [
            (
                "家事への転用 作業机",
                [("DEBIT", "owner_draw", 141216, None), ("CREDIT", "tools", 141216, None)],
            ),
            (
                "家事への転用の時価 作業机",
                [
                    ("DEBIT", "owner_draw", 20000, None),
                    ("CREDIT", "owner_contribution", 18182, "sale_taxable_standard"),
                    ("CREDIT", "output_tax", 1818, None),
                ],
            ),
        ],
    ),
    "転用、時価の入力無し": (
        REGULAR,
        THIRD,
        None,
        {"kind": "PRIVATE_USE"},
        [
            (
                "家事への転用 作業机",
                [("DEBIT", "owner_draw", 152291, None), ("CREDIT", "tools", 152291, None)],
            )
        ],
    ),
    "転用、一括償却資産": (
        LUMP_SUM,
        THIRD,
        None,
        {"kind": "PRIVATE_USE", "proceeds_amount": 60001},
        [
            (
                "家事への転用の時価 作業机",
                [
                    ("DEBIT", "owner_draw", 20000, None),
                    ("CREDIT", "owner_contribution", 20000, "sale_taxable_standard"),
                ],
            )
        ],
    ),
}


def _dispose(
    api: Api, asset: dict[str, Any], ratio: tuple[int, int], settings: Any, body: Any
) -> list[Any]:
    if settings:
        api.put("/fiscal-years/2026/settings", {**SETTINGS, **settings})
    bought = api.entry("tools", "cash", 170_000, "2026-01-10")
    made = api.post(
        "/fixed-assets",
        {
            "name": "作業机",
            "account_code": "tools",
            "asset_class": "TOOLS",
            "acquired_on": "2026-01-10",
            "service_started_on": "2026-01-10",
            "acquisition_amount": bought["lines"][0]["amount"],
            "acquisition_entry_id": bought["id"],
            "usages": [
                {"business_num": ratio[0], "business_den": ratio[1], "valid_from": "2026-01-10"}
            ],
            **asset,
        },
    )
    body = {"disposed_on": "2026-05-20", "cash_account_code": "cash", **body}
    disposal = api.post(f"/fixed-assets/{made['id']}/disposal", body)["disposal"]
    entries = [api.get(f"/journal-entries/{x['id']}") for x in disposal["entries"]]
    assert {x["entry_date"] for x in entries} <= {"2026-05-20"}
    assert api.services.inspect() == {}
    return [
        (
            x["description"],
            [
                (n["side"], n["account_code"], n["amount"], n["tax_category_code"])
                for n in x["lines"]
            ],
        )
        for x in entries
    ]


@pytest.mark.parametrize("name", CASES)
def test_disposal_entries(api: Api, name: str) -> None:
    asset, ratio, settings, body, expected = CASES[name]
    assert _dispose(api, asset, ratio, settings, body) == expected


@given(
    kind=st.sampled_from(["RETIRED", "SOLD", "PRIVATE_USE"]),
    treatment=st.sampled_from(["STRAIGHT_LINE", "LUMP_SUM_3Y", "EXPENSE"]),
    amounts=st.lists(st.integers(0, 10**7), min_size=4, max_size=4),
    num=st.integers(0, 7),
)
def test_every_entry_balances(kind: Kind, treatment: str, amounts: list[int], num: int) -> None:
    rest, proceeds, insurance, expense = amounts
    # 除却で受け取れるのは、帳簿価額まで
    found = Disposal(
        kind=kind,
        treatment=treatment,
        book=rest + proceeds + insurance,
        ratio=Ratio(num, 7),
        proceeds=proceeds,
        insurance=insurance,
        expense=expense,
        tax_category_code="sale_taxable_standard",
    )
    if kind == "RETIRED" and proceeds + insurance > found.removed:
        return
    for entry in entries(found, Accounts("tools", "cash", "draw", "contribution")):
        sides = {
            side: sum(x.amount for x in entry.lines if x.side == side)
            for side in ("DEBIT", "CREDIT")
        }
        assert sides["DEBIT"] == sides["CREDIT"] > 0
        assert all(x.amount > 0 for x in entry.lines)
