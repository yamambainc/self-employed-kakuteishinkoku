# 取込の API

明細のファイルを検証し、明細と取引にする API です。処理は[明細の取込](../flows/source-import.md)に書きます。

## POST /imports

`multipart/form-data` で送る。

| 項目 | 必須 | 内容 |
|---|---|---|
| `file` | 必須 | 取込元のファイル |
| `format` | 任意 | 形式。自動で決まらないときに指定する |
| `source_id` | 任意 | 取込元。ファイルに口座番号が無いときに指定する |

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
  "new_count": 12,
  "duplicate_count": 3,
  "auto_posted_count": 2,
  "before_booking_count": 0,
  "missing_periods": []
}
```

- `checks` は、通った検証の種類とする。
- `before_booking_count` は、新しい明細のうち、`booking_started_on` より前で取引を作らないものの件数とする。
- `dry_run` では `import_id` を空にし、`auto_posted_count` に確定する見込みの件数を入れる。

## エラー

| `code` | 状態コード | 条件 |
|---|---|---|
| `unsupported_format` | 422 | 対応する形式が無い |
| `ambiguous_format` | 422 | 形式が 1 つに決まらない。候補を返す |
| `source_required` | 422 | 取込元が決まらない。口座番号のある形式では、取込元の登録に使う値を `detected` に返す。登録済みの取込元の候補と、同じ明細の件数を `candidates` に返す |
| `source_account_mismatch` | 422 | 指定した取込元と口座番号が違う |
| `unsupported_file_type` | 422 | テキストとして読めない |
| `invalid_file` | 422 | 読めない行、または残高、件数、合計の不一致。行の番号と理由を返す |
| `file_already_imported` | 409 | 同じ内容のファイルを取込済み |
| `statement_conflict` | 409 | 取込済みの明細と食い違う。日付を返す |
| `balance_discontinuity` | 409 | 直前の期間の残高とつながらない |
| `object_store_unavailable` | 503 | 元のファイルを保存できない |

- エラーのときは、明細もファイルも保存しない。
