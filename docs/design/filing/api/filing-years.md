# 申告の年分の API

決算の取込、計算、確定、書類の出力の API です。処理は[決算の取込](../flows/closing-import.md)と[申告の確定](../flows/finalization.md)に書きます。

## GET /filing-years/{year}/closing-status

```json
{
  "imported": {"kind": "FINAL", "snapshot_id": "0199…", "revision": 1},
  "status": "NEWER_AVAILABLE",
  "available": {"kind": "FINAL", "snapshot_id": "019a…", "revision": 2}
}
```

- `status` は、`NOT_IMPORTED`、`UP_TO_DATE`、`UP_TO_DATE_SAME_CONTENT`、`NEWER_AVAILABLE`、`WITHDRAWN`、`NOT_FOUND`、`TRIAL_CURRENT`、`TRIAL_OUTDATED`、`FINAL_AVAILABLE`、`UNKNOWN` のどれかとする。
- 決算サービスに接続できないときも 200 とし、`status` を `UNKNOWN` にする。

## POST /filing-years/{year}/closing-imports

`{"kind": "FINAL", "snapshot_id": "019a…"}` または `{"kind": "TRIAL"}` を送る。

- `?dry_run=true` では、今の決算との金額の違いを返す。
- 応答（201）は、取り込んだ決算と、確認のやり直しが要る項目とする。

| `code` | 状態コード | 条件 |
|---|---|---|
| `filing_finalized` | 409 | 申告が確定している |
| `snapshot_not_current` | 409 | 指定した版が、現在の版でない |
| `trial_not_available` | 409 | 決算サービスが試算を作れない。理由を返す |
| `snapshot_hash_mismatch` | 409 | 内容とハッシュが合わない |
| `contract_unsupported` | 422 | 契約の版を変換できない |
| `books_unavailable` | 503 | 決算サービスに接続できない |

## GET /filing-years/{year}/calculation

- 欄ごとの値と、計算の段階ごとの根拠を返す。
- 使った決算の `kind` と、`TRIAL` のときの `trial_notes` を必ず含める。
- 書類を出力できない理由があれば、`filing_blocked` に入れる。計算は返す。
- 計算できないときは、`closing_not_imported`（409）、`tax_rule_missing`、`unsupported_condition`（422）とし、足りないものをすべて返す。

## POST /filing-years/{year}/finalize と unfinalize

- 確定できない条件が残っていれば `finalization_blocked`（409）とし、`blockers` を返す。形は[締めの前の検査](../../books/api/fiscal-years.md#get-fiscal-yearsyearclosing-check)と同じとする。
- 決算サービスに接続できなければ `books_unavailable`（503）とする。
- 前の年分の決算が古いなど、確認が要る条件は、`acknowledged` に `code` を入れて送らなければ `acknowledgement_required`（409）とする。
- `unfinalize` は `reason` を必須とする。後の年分が確定していれば `later_year_finalized`（409）とする。

## 書類の出力

`GET /filing-years/{year}/reports/{書類}.pdf` は、[申告の控え](../output/README.md#申告の控え)を返す。書類は、`blue-return`、`income-expense-statement`、`income-tax-return`、`consumption-tax-return` とする。

`GET /filing-years/{year}/transcription/{書類}` は、同じ書類の[転記の一覧](../output/README.md#転記の一覧)を返す。

`GET /filing-years/{year}/etax-data/{手続}` は、[e-Tax データ](../output/etax-data.md)のファイルを返す。手続は、`income-tax`、`consumption-tax` とする。

- `?dry_run=true` では、ファイルの代わりに、検査の結果と、利用者が補う項目を返す。

| `code` | 状態コード | 条件 |
|---|---|---|
| `closing_not_imported` | 409 | 決算を取り込んでいない |
| `unsupported_items_unconfirmed` | 409 | 対応していないものの有無に答えていない |
| `unsupported_items_exist` | 409 | 対応していないものがあると答えた |
| `report_not_applicable` | 409 | 年分の設定では使わない書類 |
| `consumption_tax_not_calculated` | 409 | 決算で消費税の計算を止めている。消費税の申告書だけに使う |
| `filing_not_finalized` | 409 | 申告が確定していない。所得税の `.xtx` だけに使う。`dry_run` では返さない |
| `closing_not_final` | 409 | 申告の確定の前で、決算が `TRIAL` か、照合の結果が「最新」でない。消費税の `.xtx` だけに使う。`dry_run` では返さない |
| `sent_status_unconfirmed` | 409 | [申告期限の後](../output/README.md#申告期限を過ぎたとき)で、送信の確認に答えていない。`.xtx` だけに使う |
| `already_sent` | 409 | 申告期限の後で、送信済みである。新しく作る `.xtx` だけに使う |
| `deadline_passed` | 409 | 期限内の控除額で作った所得税の確定版で、期限内に送信した答えが無い |
| `schema_not_installed` | 409 | スキーマを取り込んでいない。`.xtx` だけに使う |
| `etax_not_supported` | 409 | 年分と時期に合う[版の組](../output/etax-schema.md#版の組)が無い。`.xtx` だけに使う |
| `required_field_missing` | 422 | 必須の欄に値が無い。欄の一覧を返す。確定版だけに使う |
| `schema_validation_failed` | 422 | スキーマの検証に通らない。`.xtx` だけに使う |
| `verification_failed` | 422 | 所得税の検算、または `.xtx` の帳票の間の一致に合わない |

- 申告を確定した年分の出力と、保存した確定版の取得では、照合の結果が「最新」でも「確認できない」でもないときは、`acknowledged_closing_status` に結果の値を入れなければ `closing_outdated`（409）とする。
- 照合の結果は、応答ヘッダ `X-Closing-Status` で返す。
- 転記の一覧のエラーは、同じ書類の控えと同じとする。
