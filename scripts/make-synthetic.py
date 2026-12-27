"""testdata/synthetic の、架空の明細を作り直す。"""

import csv
import io
from collections.abc import Sequence
from pathlib import Path

OUT = Path(__file__).parent.parent / "testdata" / "synthetic"

# 日付（令和の年月日）、入払区分、取引区分、金額、振込依頼人名
Row = tuple[str, str, str, int, str]


def zengin(
    period: tuple[str, str],
    exported: str,
    opening: int,
    rows: Sequence[Row],
    account: str = "9999999",
) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    head = ["1", "03", "0", exported, *period, "0310", "ｼﾞ-ｴﾑｵ-ｱｵｿﾞﾗﾈﾂﾄ", "999", "ｶｸｳｼﾃﾝ"]
    writer.writerow([*head, "000", "1", account, "ｶｸｳ ﾀﾛｳ", "1", "", str(opening), ""])
    balance = opening
    for no, (day, direction, kind, amount, name) in enumerate(rows, 1):
        balance += amount if direction == "1" else -amount
        writer.writerow(
            ["2", str(no), day, day, direction, kind, str(amount), "0", *[""] * 6, name, *[""] * 5]
        )
    totals = []
    for direction in ("1", "2"):
        amounts = [r[3] for r in rows if r[1] == direction]
        totals += [str(len(amounts)), str(sum(amounts))]
    sign = "1" if balance >= 0 else "2"
    writer.writerow(["8", *totals, sign, str(abs(balance)), str(len(rows)), ""])
    writer.writerow(["9", str(len(rows)), "1", ""])
    return out.getvalue().encode("cp932")


APRIL: Sequence[Row] = (
    ("080410", "2", "18", 5500, ""),
    ("080410", "2", "18", 3300, ""),
    ("080410", "2", "18", 3300, ""),
    ("080415", "2", "18", 12000, ""),
    ("080418", "2", "14", 8640, "ｶｸｳﾃﾞﾝﾘﾖｸ(ｶ"),
    ("080425", "2", "11", 60000, "ｶｸｳﾌﾄﾞｳｻﾝ(ﾕ"),
    ("080430", "1", "11", 98790, "ｶ)ｶｸｳｼﾖｳｼﾞ"),
)
MAY: Sequence[Row] = (
    ("080507", "2", "18", 4320, ""),
    ("080518", "2", "14", 9720, "ｶｸｳﾃﾞﾝﾘﾖｸ(ｶ"),
    ("080525", "2", "11", 60000, "ｶｸｳﾌﾄﾞｳｻﾝ(ﾕ"),
    ("080529", "1", "11", 110000, "ｶ)ｶｸｳｼﾖｳｼﾞ"),
)
# 4 月 15 日の出金の、移動先の口座
SAVINGS: Sequence[Row] = (("080415", "1", "18", 12000, ""),)
OPENING = 1_000_000


def main() -> None:
    after_april = OPENING + sum(r[3] if r[1] == "1" else -r[3] for r in APRIL)
    files = {
        "gmo_aozora_2026-04.csv": zengin(("080401", "080430"), "080501", OPENING, APRIL),
        "gmo_aozora_2026-05.csv": zengin(("080501", "080531"), "080601", after_april, MAY),
        "gmo_aozora_2026-04_05.csv": zengin(
            ("080401", "080531"), "080601", OPENING, (*APRIL, *MAY)
        ),
        "gmo_aozora_savings_2026-04.csv": zengin(
            ("080401", "080430"), "080501", OPENING, SAVINGS, account="3333333"
        ),
    }
    for name, content in files.items():
        (OUT / name).write_bytes(content)


if __name__ == "__main__":
    main()
