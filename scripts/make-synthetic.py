"""testdata/synthetic の、架空の明細を作り直す。"""

import csv
import io
import unicodedata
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
FIRST_USE_OPENING = 600_000


# 通常の CSV とデビットの利用明細。カードの支払いの、日付と金額ごとの店名と承認番号
CARD = {
    ("080410", 5500): [("カクウ　ブング", "100001")],
    ("080410", 3300): [("KAKU *BOOKS", "100002"), ("KAKU *BOOKS", "100003")],
    ("080507", 4320): [("KAKU CLOUD", "100004")],
}
CSV_HEADER = ("日付", "摘要", "入金金額", "出金金額", "残高", "メモ")
DEBIT_HEADER = (
    "利用日",
    "利用内容",
    "金額",
    "現地通貨(額)",
    "通貨コード",
    "円換算レート",
    "ATM手数料",
    "承認番号",
    "ステータス",
)


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writerows([header, *rows])
    return out.getvalue().encode("cp932")


def _day(day: str) -> str:
    return f"{2018 + int(day[:2])}{day[2:]}"


def plain_csv(opening: int, rows: Sequence[Row]) -> bytes:
    """全銀協形式と同じ明細の、通常の CSV。新しい順に並べる。"""
    shops = {key: list(value) for key, value in CARD.items()}
    balance = opening
    found = []
    for day, direction, kind, amount, name in rows:
        balance += amount if direction == "1" else -amount
        if (day, amount) in shops:
            shop, approval = shops[day, amount].pop(0)
            abroad = "　海外" if shop == "KAKU CLOUD" else ""
            text = f"Visaデビット利用{abroad} {shop} 承認番号：{approval} TID：{'0' * 15}"
        elif kind == "11":
            text = f"振込 {unicodedata.normalize('NFKC', name)}"
        else:
            text = "口座振替" if name else "普通預金"
        amounts = (str(amount), "") if direction == "1" else ("", str(amount))
        found.append((_day(day), text, *amounts, str(balance), ""))
    return _table(CSV_HEADER, found[::-1])


def first_use_csv() -> bytes:
    """初めて使う人の 1 年。源泉徴収された入金、手数料と利息、額の大きい買い物がある。"""
    paid = "Visaデビット利用 {} 承認番号：{} TID：" + "0" * 15
    balance = FIRST_USE_OPENING
    found = []
    for day, text, amount in (
        ("20260105", paid.format("KAKU *CLOUD", "300001"), -1650),
        ("20260125", "振込 カ)カクウシヨウジ", 299370),
        ("20260210", "振込手数料", -145),
        ("20260215", "利息", 12),
        ("20260310", "振込手数料", -145),
        ("20260402", paid.format("カクウデンキ", "300002"), -198000),
        ("20260520", "振込 カクウフドウサン(ユ", -85000),
        ("20261220", paid.format("KAKU *CLOUD", "300003"), -1650),
    ):
        balance += amount
        amounts = (str(amount), "") if amount > 0 else ("", str(-amount))
        found.append((day, text, *amounts, str(balance), ""))
    return _table(CSV_HEADER, found[::-1])


def debit_csv() -> bytes:
    """デビットの利用明細。1 件は、銀行の明細より 1 日早い。"""
    rows = []
    for (day, amount), shops in CARD.items():
        for shop, approval in shops:
            used = f"{int(day) - 1:06}" if shop == "KAKU CLOUD" else day
            foreign = (
                ("28.80", "USD", "150.00") if shop == "KAKU CLOUD" else (f"{amount}.0", "", "")
            )
            rows.append((_day(used), shop, str(amount), *foreign, "", approval, "確定済"))
    return _table(DEBIT_HEADER, rows)


def _year() -> Sequence[Row]:
    """1 年分の明細。画面の見本（docs/design/screens）の、6 月末と決算の金額に合わせる。

    自動で確定できるように、未払金の残りと同じ額の出金を避ける。
    """
    client, ads, card = "ｶ)ｶｸｳｼﾖｳｶｲ", "ｶ)ｶｸｳｺｳｺｸ", "ｶｸｳｶ-ﾄﾞ"
    owner, landlord, phone = "ｶｸｳ ﾀﾛｳ", "ｶｸｳﾌﾄﾞｳｻﾝ(ﾕ", "ｶｸｳﾂｳｼﾝ"
    rows: list[Row] = [
        ("080115", "2", "11", 40000, ads),
        ("080120", "2", "11", 20000, owner),
        ("080127", "2", "14", 140000, card),
        ("080130", "1", "11", 180000, client),
        ("080215", "2", "11", 20000, ads),
        ("080227", "1", "11", 230000, client),
        ("080315", "2", "11", 50000, ads),
        ("080320", "2", "11", 20000, owner),
        ("080327", "2", "14", 20000, card),
        ("080330", "1", "11", 210000, client),
        ("080410", "1", "11", 30000, owner),
        ("080415", "2", "18", 280000, "ｶｸｳﾃﾞﾝｷ"),
        ("080416", "2", "11", 10000, ads),
        ("080420", "2", "11", 20000, owner),
        ("080430", "1", "11", 80000, client),
        ("080510", "1", "11", 70000, owner),
        ("080515", "2", "11", 80000, ads),
        ("080520", "2", "11", 40000, owner),
        ("080527", "2", "14", 40000, card),
        ("080529", "1", "11", 280000, client),
        ("080610", "2", "11", 25000, ads),
        ("080615", "2", "11", 25000, ads),
        ("080617", "2", "11", 15000, owner),
        ("080618", "2", "11", 15000, owner),
        ("080620", "2", "18", 150000, "ｶｸｳｶｸﾞ"),
        ("080630", "1", "11", 150000, client),
    ]
    for month in range(7, 13):
        rows += [
            (f"08{month:02}10", "2", "14", 11000, phone),
            (f"08{month:02}15", "2", "11", 60000 if month < 12 else 62180, ads),
            (f"08{month:02}20", "2", "11", 190000, owner),
            (f"08{month:02}25", "2", "11", 100000, landlord),
            # 5 回は別の取引先から、源泉徴収の 20,420 円を引かれて入る
            (f"08{month:02}28", "1", "11", 554580, "ｶ)ｶｸｳｼﾖｳｼﾞ")
            if month < 12
            else (f"08{month:02}28", "1", "11", 575000, client),
        ]
    # 請求 A-003 と A-004 の入金。源泉徴収され、A-003 は手数料も引かれている
    rows += [("080729", "1", "11", 98790, "ｶ)ｶｸｳｼﾖｳｼﾞ"), ("080831", "1", "11", 99790, "ｶ)ｶｸｳｼﾖｳｼﾞ")]
    return sorted(rows, key=lambda row: row[0])


def main() -> None:
    after_april = OPENING + sum(r[3] if r[1] == "1" else -r[3] for r in APRIL)
    files = {
        "gmo_aozora_2026-04.csv": zengin(("080401", "080430"), "080501", OPENING, APRIL),
        "gmo_aozora_2026-05.csv": zengin(("080501", "080531"), "080601", after_april, MAY),
        "gmo_aozora_2026-04_05.csv": zengin(
            ("080401", "080531"), "080601", OPENING, (*APRIL, *MAY)
        ),
        "gmo_aozora_2026_year.csv": zengin(("080101", "081231"), "090101", OPENING, _year()),
        "gmo_aozora_csv_2026-04_05.csv": plain_csv(OPENING, (*APRIL, *MAY)),
        "gmo_aozora_debit_2026-04_05.csv": debit_csv(),
        "gmo_aozora_csv_first_use.csv": first_use_csv(),
        "gmo_aozora_savings_2026-04.csv": zengin(
            ("080401", "080430"), "080501", OPENING, SAVINGS, account="3333333"
        ),
    }
    for name, content in files.items():
        (OUT / name).write_bytes(content)


if __name__ == "__main__":
    main()
