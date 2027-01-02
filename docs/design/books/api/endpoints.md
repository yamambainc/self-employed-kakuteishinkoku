# 決算サービスの API

パスは `/api/books/v1` を省いて書きます。共通の決まりは[API の規約](../../shared/api-conventions.md)に従います。

次の `POST` は `?dry_run=true` を受け付ける。

- 明細の取込
- 取引の仕訳
- 仕訳の登録、訂正、取り消し
- 請求の登録、取り消し
- 消込、消込の取り消し
- 除却、売却、転用
- 決算の仕訳

## 年分と税マスタ

| メソッドとパス | 内容 |
|---|---|
| `GET /fiscal-years`、`POST /fiscal-years`、`PATCH /fiscal-years/{year}` | 年分の一覧、作成、廃業した日の変更 |
| `GET /fiscal-years/{year}/settings`、`PUT` 同じ | 設定の取得、[変更](fiscal-years.md) |
| `GET /fiscal-years/{year}/settings-check` | [設定と合わないものの検査](fiscal-years.md#get-fiscal-yearsyearsettings-check) |
| `GET /fiscal-years/{year}/opening-balances`、`PUT` 同じ | 最初の年分の期首残高 |
| `GET /fiscal-years/{year}/confirmations`、`POST` 同じ | 確認の一覧、登録 |
| `GET /fiscal-years/{year}/statement-gaps` | 年分の中の、[明細の無い期間](../flows/source-import.md#残高のつながり)と、直し方 |
| `GET /fiscal-years/{year}/statement-details`、`POST`、`PUT`、`DELETE` | [決算書の内訳](../data-model/statement-details.md) |
| `GET /tax-rules`、`GET /tax-rules/{code}?date=` | 決算に使う[税マスタの参照](../../shared/tax-master.md#参照) |

## 科目と取引先

| メソッドとパス | 内容 |
|---|---|
| `GET /accounts`、`POST`、`PATCH /accounts/{code}` | 勘定科目 |
| `GET /report-lines` | 科目の `report_line` に選べる、決算書の行 |
| `GET /tax-categories` | 税区分 |
| `GET /partners`、`POST`、`PATCH /partners/{id}` | 取引先と別名、登録番号 |
| `GET /apportionment-rules`、`POST`、`PATCH /apportionment-rules/{id}` | 按分の割合 |
| `GET /apportionment-rules/applicable?account_code=&partner_id=&date=` | 支払いのときに使う割合。`timing` が `YEAR_END` なら返さない |
| `GET /apportionment-rules/{id}/split?amount=` | [事業の分と家事の分](../calculation/apportionment.md#端数処理)に分けた額 |
| `GET /posting-rules`、`POST`、`PATCH /posting-rules/{id}` | 仕訳ルール |

## 取込と取引

| メソッドとパス | 内容 |
|---|---|
| `GET /import-sources`、`POST`、`PATCH /import-sources/{id}` | 取込元 |
| `POST /imports` | [ファイルの取込](imports.md) |
| `GET /import-sources/{id}/balance-confirmations`、`POST` 同じ | 残高の確認 |
| `GET /imports` | 取込の履歴 |
| `GET /source-lines` | 明細の検索 |
| `GET /transactions`、`GET /transactions/{id}` | [取引の検索](transactions.md) |
| `GET /transactions/{id}/suggestions` | 仕訳の候補 |
| `POST /transactions/{id}/posting` | 取引の仕訳 |
| `GET /transaction-groups`、`GET /transaction-groups/transactions` | [相手ごとの未仕訳の取引](bulk-posting.md#get-transaction-groups) |
| `POST /transactions/bulk-posting` | [まとめて仕訳](bulk-posting.md#post-transactionsbulk-posting) |
| `POST /transactions/{id}/posting/release` | [登録済みの仕訳との対応](transactions.md#post-transactionsidpostingrelease)を外す |
| `GET /source-lines/{id}/link-candidates?from=&to=` | [結び付ける取引の候補](transactions.md#get-source-linesidlink-candidates) |
| `POST /source-lines/{id}/link`、`POST /source-lines/{id}/unlink` | 明細の結び付けと取り消し |
| `POST /source-lines/{id}/exclude` | `DETAIL` の明細を対象外にする |
| `POST /transactions/{id}/merge`、`POST /transactions/{id}/unmerge` | 口座間の移動のまとめと取り消し |

## 仕訳と売掛金

| メソッドとパス | 内容 |
|---|---|
| `GET /journal-entries`、`POST`、`GET /journal-entries/{id}` | [仕訳](journal-entries.md) |
| `POST /journal-entries/{id}/correct`、`POST /journal-entries/{id}/reverse` | 訂正、取り消し |
| `POST /journal-entries/bulk-reversal`、`POST /journal-entries/bulk-reversal/check` | [まとめた取り消し](bulk-reversal.md) |
| `POST /journal-entries/document-handling` | [証憑の無い経費の扱い](journal-entries.md#post-journal-entriesdocument-handling) |
| `GET /invoices?as_of=`、`POST`、`PATCH /invoices/{id}` | 請求の一覧、登録、[変更](../data-model/receivables.md#invoice)。`as_of` の日の残高を返す |
| `GET /invoices/{id}` | 1 つの請求と、その消込 |
| `GET /invoices/{id}/suggested-allocation?as_of=&received_amount=` | 請求を選んだときの、[割り当ての初めの額](../flows/settlement.md#割り当ての初めの額) |
| `POST /invoices/{id}/void` | 請求の取り消し |
| `GET /transactions/{id}/settlement-suggestions` | 消込の候補 |
| `GET /settlements/receipts` | 請求への入金と思われる、未仕訳の入金 |
| `GET /fiscal-years/{year}/withholdings` | 支払者ごとの[源泉徴収税額](../data-model/receivables.md#源泉徴収税額の集計) |
| `GET /open-liabilities?as_of=` | [未決済の負債](../flows/posting.md#未決済の負債) |
| `POST /settlements`、`POST /settlements/{id}/void` | [消込](settlements.md) |

## 証憑と固定資産

| メソッドとパス | 内容 |
|---|---|
| `POST /documents`、`GET /documents`、`GET /documents/{id}`、`PATCH` 同じ | [登録](documents.md#post-documents)、検索、1 件の取得、検索項目の変更 |
| `GET /documents/{id}/content` | ファイルの取得 |
| `GET /journal-entries/document-candidates?date=&amount=&q=` | [証憑を結び付ける仕訳の候補](documents.md#get-journal-entriesdocument-candidates) |
| `GET /journal-entries/document-match?amount=&date=` | [証憑の金額と一致する仕訳](documents.md#get-journal-entriesdocument-match) |
| `POST /documents/{id}/links`、`DELETE /documents/{id}/links/{linkId}` | [結び付け](documents.md#post-documentsidlinks)、結び付けの取り消し |
| `POST /documents/{id}/void` | 無効にする |
| `GET /fixed-assets`、`POST`、`GET /fixed-assets/{id}`、`PUT` 同じ | 固定資産 |
| `GET /fixed-assets/options` | 選べる処理と、選べない理由 |
| `POST /fixed-assets/schedule` | 登録する前の、償却の予定 |
| `POST /fixed-assets/entry` | 経費の仕訳を、[固定資産の科目に変えた内容](../data-model/fixed-assets.md#固定資産の科目への変更)。仕訳は登録しない |
| `GET /fixed-assets/unregistered` | 台帳に無い取得の仕訳 |
| `GET /fiscal-years/{year}/asset-candidates` | [固定資産かもしれない経費](../data-model/fixed-assets.md#固定資産かもしれない経費)のうち、確かめていないもの |
| `POST /journal-entries/{id}/asset-review` | 固定資産でないことの確認 |
| `POST /fixed-assets/{id}/void` | 誤って登録した資産の取り消し |
| `POST /fixed-assets/{id}/disposal` | 除却、売却、転用 |
| `POST /fixed-assets/{id}/disposal/void` | 除却、売却、転用の取り消し |
| `GET /fiscal-years/{year}/depreciation` | 償却の計算結果 |

## 集計と締め

- `from` と `to` は日付とする。資産推移では `2026-01` の形の月とする。
- 損益計算書と総勘定元帳の期間は、1 つの年分の中に限る。

帳簿は `journal`、`ledger`、`receivable-ledger`、`fixed-asset-register` とする。

| メソッドとパス | 内容 |
|---|---|
| `GET /reports/balance-sheet?date=` | 貸借対照表 |
| `GET /reports/income-statement?from=&to=&include_adjustments=` | 損益計算書 |
| `GET /reports/asset-trend?from=&to=&include_adjustments=` | 資産推移 |
| `GET /reports/ledger?account=&from=&to=` | 総勘定元帳 |
| `GET /fiscal-years/{year}/adjustments/{種類}`、`POST` 同じ | [決算の仕訳](fiscal-years.md) |
| `GET /fiscal-years/{year}/closing-check` | 締めの前の検査 |
| `POST /fiscal-years/{year}/close`、`POST /fiscal-years/{year}/reopen` | 締め、締めの解除 |
| `POST /fiscal-years/{year}/closing-files` | 締めた帳簿の保存のやり直し |
| `GET /fiscal-years/{year}/snapshots` ほか | [決算スナップショット](fiscal-years.md#決算スナップショット) |
| `GET /fiscal-years/{year}/consumption-tax` | 消費税の計算結果、根拠、納税義務の判定、方法の比較 |
| `GET /fiscal-years/{year}/inventory-adjustments`、`POST` 同じ、`DELETE` 同じ`/{id}` | 棚卸資産の調整 |
| `GET /tax-options?year=` | その年分に選べる消費税の特例 |
| `GET /tax-status?year=` | 登録、届出、過去の売上の答えから求めた納税義務と、それに合う設定 |
| `GET /fiscal-years/{year}/ledgers/{帳簿}?format=` | [帳簿](../output/ledgers.md)。`format` は `pdf` か `csv` |
| `POST /backups`、`GET /backups` | バックアップ |
| `GET /backups/monthly`、`POST` 同じ | [毎月の自動のバックアップ](../../system/backup.md#毎月の自動のバックアップ)の状態、やり直し |
| `GET /backups/broken-documents`、`POST` 同じ、`POST` 同じ`/{id}/lost` | [壊れた証憑](../../system/backup.md#壊れた証憑)の一覧、ファイルの入れ直し、元のファイルが無いことの記録 |
| `GET /health` | 起動の確認 |
