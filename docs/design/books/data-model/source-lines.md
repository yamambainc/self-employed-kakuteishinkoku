# 明細の取込

口座やカードのファイルから読んだ明細を、取り込んだ内容のまま持つテーブルです。
仕訳は明細から直接作らず、[取引](transactions.md)から作ります。

## import_source

明細を出す口座またはカード。ファイルの形式ではなく、口座やカードごとに 1 行を持つ。

| 列 | 内容 |
|---|---|
| `name` | 画面に出す名前 |
| `nature` | 明細の性質。下の表のどちらか |
| `ledger_account_code` | `LEDGER` のとき、残高を持つ科目 |
| `parent_source_id` | `DETAIL` のとき、実際にお金が動く取込元 |
| `booking_started_on` | `LEDGER` のとき、取引を作り始める日。下の「取引を作り始める日」で決める |
| `opened_on`、`closed_on` | 利用を始めた日と終えた日。明細の期間の欠けを判定する |
| `external_account_hash` | 口座番号の照合用のハッシュ |
| `account_label` | 口座番号の下 3 桁 |

| `nature` | 意味 | 例 |
|---|---|---|
| `LEDGER` | 科目の残高を動かす明細 | 銀行口座（普通預金）、クレジットカード（未払金） |
| `DETAIL` | 別の取込元の明細の内訳を示す明細 | デビットカードの利用明細 |

- `ledger_account_code` は `LEDGER` の取込元の間で重複を許さない。
  - 同じ口座を 2 つの取込元に登録して、二重に計上することを防ぐため。
- クレジットカードを `LEDGER` とするのは、利用した時点で未払金が増えるため。

### 取引を作り始める日

| 科目の分類 | `booking_started_on` |
|---|---|
| 資産（預金など） | 最初の年分の `book_start_date` とし、ほかの日にはできない |
| 負債（クレジットカード） | 最初の年分の `book_start_date` を既定とし、利用者が後の日を選べる |

- 口座の帳簿残高は期首残高から続くので、開始日より後の明細を 1 件でも抜かすと、残高が合わなくなる。
- ファイルの最初の日を基準にしない。新しい月から先に取り込むと、後から届く古い月に取引ができないため。
- カードで後の日を選ぶのは、[引き落としの日に経費を計上していた期間](transactions.md#クレジットカード)があるときとする。
- 取り込んだ後は、早めることだけができる。早めると、その日以後の明細に、抜けている取引を作る。
- その日以後の明細に取引が無いものは、データの検査とホームの「残っている作業」に出す。

どの順でファイルを取り込んでも、明細と取引は同じ集まりになる。

## source_balance_confirmation

残高を持たない形式の `LEDGER` の取込元について、利用者が確認した残高を持つ。

- 列は `source_id`、`as_of`、`amount`、`covered_from`、`actor` とする。
- カードでは、`as_of` の日までに利用して、まだ引き落とされていない額を `amount` に入れる。
- `covered_from` から `as_of` までの明細を、すべて取り込んだことの確認も兼ねる。

## import_file

| 列 | 内容 |
|---|---|
| `source_id` | 取込元 |
| `document_id` | 保管した元ファイル |
| `format` | 取込アダプタの名前 |
| `period_from`、`period_to` | ファイルが対象とする期間 |
| `exported_on` | ファイルの作成日 |
| `opening_amount`、`closing_amount` | 期間の前後の残高。無い形式では空 |

- 同じ内容のファイルは、SHA-256 の一意制約で 2 回目の取込を拒否する。

## source_line

| 列 | 内容 |
|---|---|
| `source_id` | 取込元 |
| `line_date` | 明細の日付 |
| `direction` | `IN`（入金、返金）、`OUT`（出金、利用） |
| `amount` | 円の金額。正の整数 |
| `balance_amount` | その明細の後の残高。無い形式では空 |
| `identity_key`、`occurrence_no` | 重複を見分ける値 |
| `kind_code` | 形式ごとの取引区分を、共通の値に直したもの |
| `counterparty_raw`、`counterparty_norm` | 相手の名前。元の文字列と正規化した文字列 |
| `description` | 摘要、店名 |
| `original_amount`、`original_currency` | 外貨の利用の金額と通貨 |
| `state` | `CONFIRMED`、`PENDING`、`SUPERSEDED` |
| `superseded_by_id` | 確定後の明細 |
| `excluded_at`、`excluded_reason` | `DETAIL` を対象外にした日時と理由 |

- (`source_id`、`identity_key`、`occurrence_no`) を一意にする。
- 金額と日付は変更しない。
- 後から取り込んだ別の形式のファイルに摘要や店名があれば、空の列だけを補う。

## source_line_origin

明細が、どのファイルの何行目に現れたかを持つ。

- 1 つの明細は、期間の重なる複数のファイルに現れることがある。
- `import_file_id`、`row_no`、元の行の全項目 `raw_json` を持つ。

## 名前の正規化

`counterparty_norm` は、次の順で作る。

1. NFKC で正規化し、半角カナを全角カナにする
2. 小さいカナを大きいカナに、長音と似た記号を長音にそろえる
3. 法人の種類の略記、空白、記号を除く

- 銀行の明細では、小さいカナや長音が別の文字で書かれるため。
- 判定の規則を変えたら、保存した `counterparty_norm` を作り直す。元の文字列は変えない。

重複の見分け方と検証は[明細の取込の流れ](../flows/source-import.md)に書く。
