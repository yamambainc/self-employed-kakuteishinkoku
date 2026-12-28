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
- 決算サービスに接続できないときと、応答が遅いときも 200 とし、`status` を `UNKNOWN` にする。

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
| `books_timeout` | 504 | 決算サービスの応答が、時間内に返らない |

## GET /filing-years/{year}/calculation

- 欄ごとの値と、計算の段階ごとの根拠を返す。
- 使った決算の `kind` と、`TRIAL` のときの `trial_notes` を必ず含める。
- 書類を出力できない理由があれば、`filing_blocked` に入れる。計算は返す。
- [利用者に確かめてもらうこと](../calculation/income-tax.md#入力の検査)があれば、`confirmations` に入れる。
- 計算できないときは、`closing_not_imported`（409）、`tax_rule_missing`、`unsupported_condition`、`filing_input_invalid`（422）とし、足りないものをすべて返す。

## POST /filing-years/{year}/finalize と unfinalize

- 確定できない条件が残っていれば `finalization_blocked`（409）とし、`blockers` を返す。形は[締めの前の検査](../../books/api/fiscal-years.md#get-fiscal-yearsyearclosing-check)と同じとする。
- 決算サービスに確かめられなければ、`books_unavailable`（503）か `books_timeout`（504）とする。
- 前の年分の決算が古いなど、確認が要る条件は、`acknowledged` に `code` を入れて送らなければ `acknowledgement_required`（409）とする。
- `unfinalize` は `reason` を必須とする。後の年分が確定していれば `later_year_finalized`（409）とする。

## 書類の出力

`GET /filing-years/{year}/reports/{書類}.pdf` は、[申告の控え](../output/README.md#申告の控え)を返す。書類は、`blue-return`、`income-expense-statement`、`income-tax-return`、`consumption-tax-return` とする。

`GET /filing-years/{year}/transcription/{書類}` は、同じ書類の[転記の一覧](../output/README.md#転記の一覧)を返す。

`GET /filing-years/{year}/etax-data/{手続}` は、保存した [e-Tax データ](../output/etax-data.md)のファイルを返す。手続は、`income-tax`、`consumption-tax` とする。

`POST` は、データを作って保存する。所得税は確定した年分だけ、消費税は[確定版を出せる](../output/README.md#出力できる状態)年分で作れる。今の版で保存済みなら、作り直さない。スキーマを後から取り込んだときと、版が変わったときに使う。

- `?dry_run=true` では、ファイルの代わりに、検査の結果と、[書類に入れない項目](../output/etax-data.md#書類に入れない項目)を返す。

| `code` | 状態コード | 条件 |
|---|---|---|
| `closing_not_imported` | 409 | 決算を取り込んでいない |
| `form_not_available` | 409 | その年分の[様式の定義](../output/forms.md)が無い |
| `calculation_changed` | 409 | 確定した年分で、[固定した計算](../data-model/calculation-run.md)と結果が違う |
| `report_not_saved` | 409 | 確定した年分で、控えか `.xtx` を保存できていない |
| `unsupported_items_unconfirmed` | 409 | 対応していないものの有無に答えていない |
| `unsupported_items_exist` | 409 | 対応していないものがあると答えた |
| `report_not_applicable` | 409 | 年分の設定では使わない書類 |
| `consumption_tax_not_calculated` | 409 | 決算で消費税の計算を止めている。消費税の申告書だけに使う |
| `filing_not_finalized` | 409 | 申告が確定していない。所得税の `.xtx` だけに使う。`dry_run` では返さない |
| `closing_not_final` | 409 | 申告の確定の前で、決算が `TRIAL` か、照合の結果が「最新」でない。消費税の `.xtx` だけに使う。`dry_run` では返さない |
| `schema_not_installed` | 409 | スキーマを取り込んでいない。取り込むコマンドを `command` で返す。`.xtx` だけに使う |
| `etax_not_supported` | 409 | 年分と時期に合う[版の組](../output/etax-schema.md#版の組)が無い。`.xtx` だけに使う |
| `required_field_missing` | 422 | 必須の欄に値が無い。欄の一覧を返す。確定版だけに使う |
| `schema_validation_failed` | 422 | 使えない文字や長さなどで、スキーマに合わない。欄ごとの理由を `errors` で返す。`.xtx` だけに使う |
| `verification_failed` | 422 | 所得税の検算、または `.xtx` の帳票の間の一致に合わない |

- 申告を確定した年分の出力と、保存した確定版の取得では、照合の結果が「最新」でも「確認できない」でもないときは、`acknowledged_closing_status` に結果の値を入れなければ `closing_outdated`（409）とする。
- 照合の結果は、応答ヘッダ `X-Closing-Status` で返す。
- 転記の一覧のエラーは、同じ書類の控えと同じとする。
