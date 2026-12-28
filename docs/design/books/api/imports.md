# 取込の API

明細のファイルを検証し、明細と取引にする API です。処理は[明細の取込](../flows/source-import.md)に書きます。

## POST /imports

`multipart/form-data` で送る。

| 項目 | 必須 | 内容 |
|---|---|---|
| `file` | 必須 | 取込元のファイル |
| `format` | 任意 | [形式の `code`](statement-formats.md#get-statement-formats)。自動で決まらないときに指定する |
| `source_id` | 任意 | 取込元。ファイルに口座番号が無いときに指定する |
| `line_choices` | 任意 | [同じかもしれない明細](#同じかもしれない明細への答え)への答え |
| `definition_hash` | 登録した形式の確定では必須 | `dry_run` の応答の値。確かめたときと同じ定義で読むために送る |

- `?dry_run=true` では、検証と照合の結果だけを返す。

応答（201。`dry_run` では 200）

```json
{
  "import_id": "0199…",
  "format": "gmo_aozora_zengin_csv",
  "format_name": "GMO あおぞらネット銀行 全銀協形式",
  "source_id": "0198…",
  "source_name": "事業用口座",
  "period": {"from": "2026-01-01", "to": "2026-03-31"},
  "checks": ["BALANCE", "COUNT", "TOTAL"],
  "totals": {"in_count": 5, "in_amount": 480000, "out_count": 10, "out_amount": 92000},
  "skipped_rows": [],
  "duplicate_lines": [],
  "pending_count": 0,
  "excluded_pending_count": 0,
  "future_count": 0,
  "definition_hash": null,
  "new_count": 12,
  "duplicate_count": 3,
  "auto_posted_count": 2,
  "before_booking_count": 0,
  "missing_periods": []
}
```

- `checks` は、通った検証の種類とする。
- `totals` は、ファイルのすべての明細の、入金と出金の件数と合計とする。
- `skipped_rows` は、[明細でない行](../flows/mapped-formats.md#明細でない行)として読み飛ばした行とする。
- `duplicate_lines` は、残高の無いファイルで、取込済みとみなした明細とする。
- `pending_count` は、未確定のまま取り込む `DETAIL` の明細の件数とする。
- `excluded_pending_count` は、未確定なので取り込まない口座とカードの明細の件数とする。
- `future_count` は、今日より後の日付の明細の件数とする。
- `definition_hash` は、組み込みの形式では空とする。
- `before_booking_count` は、新しい明細のうち、`booking_started_on` より前で取引を作らないものの件数とする。
- `dry_run` では `import_id` を空にし、`auto_posted_count` に確定する見込みの件数を入れる。

## 同じかもしれない明細への答え

`possible_duplicate_lines` は、確かめる行ごとに、すべての候補を返す。

```json
{
  "rows": [
    {"row_no": 5, "candidates": [{"source_line_id": "0199…", "difference": "AMOUNT", "amount": 1500}]}
  ]
}
```

- `difference` は、`TEXT`（相手や摘要が違う）か `AMOUNT`（金額が違う）とする。

答えは、`line_choices` に JSON で送る。

```json
[{"row_no": 5, "same_as": "0199…", "amount_from": "FILE"}]
```

- 別の明細なら、`same_as` を `null` にする。
- `amount_from` は、`difference` が `AMOUNT` のときに必須とする。ファイルの額が正しければ `FILE`、取込済みの額が正しければ `STORED` とする。
- `duplicate_lines` の行を別の明細に変えるときも、`same_as` を `null` にして送る。
- 答えが違えば、同じ `Idempotency-Key` でも違う内容とみなす。

## エラー

| `code` | 状態コード | 条件 |
|---|---|---|
| `unsupported_format` | 422 | 対応する形式が無い |
| `ambiguous_format` | 422 | 形式が 1 つに決まらない。候補を返す |
| `source_required` | 422 | 取込元が決まらない。口座番号のある形式では、取込元の登録に使う値を `detected` に返す。登録済みの取込元の候補と、同じ明細の件数を `candidates` に返す |
| `source_nature_mismatch` | 422 | 指定した取込元が、ファイルの用途と合わない |
| `source_account_mismatch` | 422 | 指定した取込元と口座番号が違う |
| `unsupported_file_type` | 422 | テキストとして読めない |
| `invalid_file` | 422 | 読めない行、または残高、件数、合計の不一致。行の番号と理由を返す |
| `file_already_imported` | 409 | 同じ内容のファイルを取込済み |
| `statement_conflict` | 409 | 取込済みの明細と食い違う。日付を返す |
| `possible_duplicate_lines` | 409 | 答えていない[同じかもしれない明細](../flows/similar-lines.md)がある。`rows` に返す |
| `reading_mismatch` | 409 | 取込済みの行を、違う日付、向き、金額で読んでいる。行の番号を返す |
| `invalid_line_choice` | 422 | 候補に無い明細、2 つの行への同じ明細、変えられない重複への答え |
| `line_already_posted` | 409 | 額を置き換える取引が仕訳済みである。その取引を返す |
| `definition_hash_required` | 422 | 登録した形式の確定で、`definition_hash` が無い |
| `format_changed` | 409 | 登録した形式の定義が、確かめたときと違う |
| `balance_discontinuity` | 409 | 直前の期間の残高とつながらない |
| `object_store_unavailable` | 503 | 元のファイルを保存できない |

- エラーのときは、明細もファイルも保存しない。
