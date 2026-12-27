# 年分と書類の API

設定の変更、決算の仕訳、締め、書類の出力の API です。処理は[締め](../flows/closing.md)に書きます。

## PUT /tax-years/{year}/settings

[設定](../data-model/tax-year.md)の全項目を送る。

- 応答は、保存した設定、税制の条件の検査の結果、設定と合わない仕訳の件数とする。
- 列の組み合わせの誤りは `invalid_setting`（422）とし、保存しない。
- 利用者の確認が要る条件は、保存したうえで `findings` に返す。

## POST /tax-years/{year}/adjustments/{種類}

種類は `depreciation`、`apportionment`、`consumption-tax` とする。

- 計算の結果から決算の仕訳を作る。すでにあれば、反対仕訳で打ち消して作り直す。
- 入力は `expected_input_hash` とし、`dry_run` の応答の値を入れる。
  - 確認した内容と違う仕訳が登録されることを防ぐため。
- 計算の入力が変わっていれば `calculation_changed`（409）とする。

## GET /tax-years/{year}/closing-check

```json
{
  "can_close": false,
  "blockers": [
    {"code": "unposted_transactions", "count": 4, "link": "/transactions?status=unposted&year=2026"}
  ],
  "notices": [
    {"code": "expenses_without_document", "count": 2, "link": "/journal-entries?has_document=false&year=2026"}
  ]
}
```

- `link` は画面のパスとする。

## POST /tax-years/{year}/close と reopen

- 締められない条件が残っていれば `closing_blocked`（409）とし、`blockers` を返す。
- `reopen` は `reason` を必須とする。後の年分が締められていれば `later_year_closed`（409）とする。

## GET /tax-years/{year}/calculation

- 欄ごとの値と、計算の段階ごとの根拠を返す。
- 対応していないものの確認が済んでいないか、「あり」のときも計算は返す。`filing_blocked` に理由を入れる。
- 計算できないときは、`tax_rule_missing` または `unsupported_condition`（422）とし、足りないものをすべて返す。

## GET /tax-years/{year}/reports/{書類}.pdf

書類は次のとおりとする。

- `blue-return`、`income-expense-statement`
- `income-tax-return`、`consumption-tax-return`
- `journal`、`ledger`、`receivable-ledger`、`fixed-asset-register`

| `code` | 状態コード | 条件 |
|---|---|---|
| `unsupported_items_unconfirmed` | 409 | 対応していないものの有無に答えていない |
| `unsupported_items_exist` | 409 | 対応していないものがあると答えた |
| `report_not_applicable` | 409 | 年分の設定では使わない書類 |
| `form_not_installed` | 409 | 様式またはスキーマのファイルを取り込んでいない |
| `verification_failed` | 422 | 検算に合わない |

## GET /tax-years/{year}/etax-data

[e-Tax データ](../output/etax-data.md)のファイルを返す。

- `?dry_run=true` では、ファイルの代わりに、検査の結果と、利用者が補う項目を返す。
- 対応していないものの確認のエラーは、書類の PDF と同じとする。転記の一覧も同じ。
- 締めていない年分では `year_not_closed`（409）とする。途中の金額を送信することを防ぐため。`dry_run` は使える。

| `code` | 状態コード | 条件 |
|---|---|---|
| `form_not_installed` | 409 | スキーマのファイルを取り込んでいない |
| `required_field_missing` | 422 | 必須の欄に値が無い。欄の一覧を返す |
| `schema_validation_failed` | 422 | スキーマの検証に通らない |
| `verification_failed` | 422 | 検算、または帳票の間の一致に合わない |
