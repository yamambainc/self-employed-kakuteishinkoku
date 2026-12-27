# API の一覧

パスは `/api/v1` を省いて書きます。

## 年分と税マスタ

| メソッドとパス | 内容 |
|---|---|
| `GET /tax-years`、`POST /tax-years` | 年分の一覧、作成 |
| `GET /tax-years/{year}/settings`、`PUT` 同じ | 設定の取得、変更 |
| `POST /tax-years/{year}/confirmations` | 確認の登録 |
| `GET /tax-years/{year}/filing-inputs` | 申告情報のまとめての取得 |
| `POST /tax-years/{year}/{種類}`、`PUT`、`DELETE` | 申告情報の種類ごとの登録、変更、取り消し |
| `GET /loss-carryovers`、`POST`、`DELETE /loss-carryovers/{id}` | 繰越損失の一覧と、過去の損失の登録、取り消し |
| `GET /tax-rules`、`GET /tax-rules/{code}?date=` | 税マスタの参照 |

- 申告情報の種類は、`profile`、`other-incomes`、`deductions`、`family-members`、`statement-details`、`prepayments` とする。

## 科目と取引先

| メソッドとパス | 内容 |
|---|---|
| `GET /accounts`、`POST`、`PATCH /accounts/{code}` | 勘定科目 |
| `GET /partners`、`POST`、`PATCH /partners/{id}` | 取引先と別名、登録番号 |
| `GET /apportionment-rules`、`POST`、`PATCH /apportionment-rules/{id}` | 按分の割合 |
| `GET /posting-rules`、`POST`、`PATCH /posting-rules/{id}` | 仕訳ルール |

## 取込と取引

| メソッドとパス | 内容 |
|---|---|
| `GET /import-sources`、`POST`、`PATCH /import-sources/{id}` | 取込元 |
| `POST /imports` | [ファイルの取込](imports.md) |
| `POST /import-sources/{id}/balance-confirmations` | 残高の確認 |
| `GET /imports`、`GET /imports/{id}` | 取込の履歴 |
| `GET /source-lines` | 明細の検索 |
| `GET /transactions`、`GET /transactions/{id}` | [取引の検索](transactions.md) |
| `GET /transactions/{id}/suggestions` | 仕訳の候補 |
| `POST /transactions/{id}/posting` | 取引の仕訳 |
| `POST /transactions/{id}/posting/release` | [登録済みの仕訳との対応](transactions.md#post-transactionsidpostingrelease)を外す |
| `POST /source-lines/{id}/link`、`POST /source-lines/{id}/unlink` | 明細の結び付けと取り消し |
| `POST /source-lines/{id}/exclude` | `DETAIL` の明細を対象外にする |
| `POST /transactions/{id}/merge`、`POST /transactions/{id}/unmerge` | 口座間の移動のまとめと取り消し |

## 仕訳と売掛金

| メソッドとパス | 内容 |
|---|---|
| `GET /journal-entries`、`POST`、`GET /journal-entries/{id}` | [仕訳](journal-entries.md) |
| `POST /journal-entries/{id}/correct`、`POST /journal-entries/{id}/reverse` | 訂正、取り消し |
| `PUT /tax-years/{year}/opening-balances` | 最初の年分の期首残高 |
| `GET /invoices?as_of=`、`POST`、`PATCH /invoices/{id}` | 請求の一覧、登録、[変更](../data-model/receivables.md#invoice)。`as_of` の日の残高を返す |
| `POST /invoices/{id}/void` | 請求の取り消し |
| `GET /transactions/{id}/settlement-suggestions` | 消込の候補 |
| `POST /settlements`、`POST /settlements/{id}/void` | [消込](settlements.md) |

## 証憑と固定資産

| メソッドとパス | 内容 |
|---|---|
| `POST /documents`、`GET /documents`、`PATCH /documents/{id}` | 登録、検索、検索項目の変更 |
| `GET /documents/{id}/content` | ファイルの取得 |
| `POST /documents/{id}/links`、`DELETE /documents/{id}/links/{linkId}` | 結び付け |
| `POST /documents/{id}/void` | 無効にする |
| `GET /fixed-assets`、`POST`、`PATCH /fixed-assets/{id}` | 固定資産 |
| `POST /fixed-assets/{id}/disposal` | 除却、売却、転用 |
| `POST /fixed-assets/{id}/disposal/void` | 除却、売却、転用の取り消し |
| `GET /tax-years/{year}/depreciation` | 償却の計算結果 |

## 集計と締め

| メソッドとパス | 内容 |
|---|---|
| `GET /reports/balance-sheet?date=` | 貸借対照表 |
| `GET /reports/income-statement?from=&to=&include_adjustments=` | 損益計算書 |
| `GET /reports/asset-trend?from=&to=&include_adjustments=` | 資産推移 |
| `GET /reports/ledger?account=&from=&to=` | 総勘定元帳 |
| `POST /tax-years/{year}/adjustments/{種類}` | [決算の仕訳](tax-years.md) |
| `GET /tax-years/{year}/closing-check` | 締めの前の検査 |
| `POST /tax-years/{year}/close`、`POST /tax-years/{year}/reopen` | 締め、締めの解除 |
| `GET /tax-years/{year}/calculation` | 申告の計算結果と根拠 |
| `GET /tax-years/{year}/reports/{書類}.pdf` | 書類の PDF |
| `GET /tax-years/{year}/etax-data` | `.xtx` の出力 |
| `GET /tax-years/{year}/transcription` | 転記の一覧 |
| `POST /backups`、`GET /backups` | バックアップ |
| `GET /health` | 起動の確認 |
