"""ZIP に入れる README.txt と index.csv。"""

from collections.abc import Sequence
from datetime import datetime

from export_contract import Excluded, File, Part
from service_platform.clock import JST
from service_platform.sheets import Column, Section, Sheet, to_csv

SERVICES = {"books": "決算", "filing": "申告"}
REASONS = {
    "MISSING": "保管場所に無かったので、入っていない",
    "DAMAGED": "壊れていたので、入っていない",
}
COLUMNS = (
    "パス",
    "種類",
    "取引日",
    "金額",
    "取引先",
    "元のファイル名",
    "SHA-256",
    "紙の写し",
    "無効の理由",
    "結び付く仕訳など",
    "登録した日時",
    "入っていない理由",
)

CONTENTS = """\
■ 中身
receipt/                領収書。年月、取引先の順。ファイル名は 取引日_金額
invoice-issued/         発行した請求書
invoice-received/       受け取った請求書
financial_statements/   確定した年分の、決算書と申告書の控え、e-Tax のデータ（.xtx）
ledgers/                締めた年分の帳簿（仕訳帳、総勘定元帳、売掛帳、固定資産台帳）
statements/             取り込んだ、口座やカードの明細
certificates/           控除証明書など、申告の証憑
other/                  そのほかの証憑
expenses-without-files/ 領収書のファイルが無い経費の一覧。年分ごと。紙で保管しているか、領収書が無い理由。
                        領収書の額は「仕訳の合計」で探す。消費税や私用の分を分けた仕訳では、「経費の金額」と違う
voided/                 登録した後に無効にした証憑
superseded/             締め直しや確定のやり直しの前の、古い帳簿と書類
db-snapshot/latest/     出力した時点のデータベース
db-snapshot/年-月/      毎月の自動のバックアップのデータベース
index.csv               全部のファイルの一覧。取引日、金額、取引先で探せる
manifest.json           データを戻すときに、ツールが読む一覧

無いものは、フォルダもありません。

■ 注意
この ZIP は暗号化されていません。氏名、取引先、金額、口座の情報が、そのまま入っています。
パソコンの故障に備えて、このパソコンとは別の場所に保管してください。

■ 入っていないもの
{missing}
・「紙の写し」の証憑の、紙の原本
・e-Tax で送信した後の、受信通知
・e-Tax のスキーマと、設定ファイル .env（新しいパソコンで作り直せます）

■ データを戻すとき
確定申告ツールを置いた場所で、次を実行します。
./restore.sh <この ZIP のパス>

ツールが無いパソコンでは、先に Docker と Git を入れ、ツールを用意します。
手順は、次のページの「新しいパソコンに移す、壊れたパソコンから戻す」にあります。
https://github.com/yamambainc/self-employed-kakuteishinkoku
"""


def local(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(JST)


def readme(created_at: str, parts: Sequence[Part]) -> bytes:
    given = {p.service for p in parts}
    missing = [
        f"・{label}の分の全部（接続できなかったので、除いて出力しました）"
        for service, label in SERVICES.items()
        if service not in given
    ]
    missing += [f"・{note}" for part in parts for note in part.notes]
    excluded = sum(len(p.excluded) for p in parts)
    lost = sum(x.file.lost_at is not None for p in parts for x in p.excluded)
    if excluded:
        missing.append(
            f"・壊れているか、保管場所に無いファイル {excluded} 件。"
            f"このうち {lost} 件は、元のファイルも無いことを確かめたもの"
            "（index.csv の「入っていない理由」にあります）"
        )
    text = (
        "確定申告ツールの、書類とデータの控え\n"
        f"出力した日時：{local(created_at):%Y-%m-%d %H:%M}（日本時間）\n\n"
        + CONTENTS.format(missing="\n".join(missing) or "・（書類は、すべて入っています）")
    )
    # Windows のメモ帳でも、文字と改行が正しく出るようにする
    return text.replace("\n", "\r\n").encode("utf-8-sig")


def index(parts: Sequence[Part]) -> bytes:
    rows = [_row(f) for p in parts for f in p.files]
    rows.sort(key=lambda r: str(r[0]))
    rows += [_row(x.file, x) for p in parts for x in p.excluded]
    columns = [Column(title, 1) for title in COLUMNS]
    return to_csv(Sheet("一覧", columns, [Section("", rows)]))


def _row(file: File, excluded: Excluded | None = None) -> list[str | int | None]:
    return [
        None if excluded else file.path,
        file.label,
        file.transaction_date,
        file.amount,
        file.counterparty,
        file.file_name,
        file.sha256,
        "紙の写し" if file.is_paper_copy else None,
        file.void_reason,
        " / ".join(file.links),
        f"{local(file.created_at):%Y-%m-%d %H:%M}",
        _reason(excluded) if excluded else None,
    ]


def _reason(excluded: Excluded) -> str:
    reason = REASONS[excluded.reason]
    if excluded.file.lost_at is None:
        return reason
    return f"{reason}。元のファイルも無いことを、{local(excluded.file.lost_at):%Y-%m-%d} に確かめた"
