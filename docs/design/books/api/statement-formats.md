# 明細の形式の API

CSV の列の対応を登録する API です。決まりは[対応づけで読む形式](../flows/mapped-formats.md)に書きます。

## GET /statement-formats

組み込みの形式と、登録した形式を返す。

```json
{
  "items": [
    {"code": "gmo_aozora_csv", "name": "GMO あおぞらネット銀行 入出金明細（通常の CSV）", "purpose": "BANK", "is_builtin": true, "is_used": true, "retired_at": null, "definition": null},
    {"code": "0199…", "name": "架空カード", "purpose": "CARD", "is_builtin": false, "is_used": false, "retired_at": null, "definition": {"encoding": "cp932"}}
  ]
}
```

- `code` は、[ファイルの取込](imports.md#post-imports)の `format` に指定する値とする。登録した形式では、`statement_format` の ID とする。

## POST /statement-formats/inspect

サンプルの中身と、対応づけの案を返す。何も保存しない。`multipart/form-data` で送る。

| 項目 | 必須 | 内容 |
|---|---|---|
| `file` | 必須 | サンプルの CSV |
| `purpose` | 必須 | 用途 |
| `reading` | 任意 | 文字コード、区切り、見出しの行の番号。省くと推定する |

応答は、推定した読み方、先頭の 20 行と末尾の 5 行、`definition` の案、見出しが同じ形式と似た形式、サンプルを読める組み込みの形式とする。

## POST /statement-formats

`multipart/form-data` で、`file`、`name`、`purpose`、`definition` を送る。

- `?dry_run=true` では、サンプルの読み取りの結果だけを返す。

応答（201。`dry_run` では 200）

```json
{
  "code": "0199…",
  "period": {"from": "2026-04-03", "to": "2026-04-26"},
  "checks": [],
  "totals": {"in_count": 1, "in_amount": 1980, "out_count": 4, "out_amount": 12650},
  "lines": [],
  "skipped_rows": [
    {"row_no": 1, "reason": "HEAD", "values": ["架空カード ご利用明細"]},
    {"row_no": 8, "reason": "RULE", "values": ["合計", "", "10,670", "", ""]}
  ],
  "pending_count": 0,
  "excluded_pending_count": 0,
  "future_count": 0,
  "same_header_formats": []
}
```

- `lines` は、読んだ明細のすべてとする。
- `skipped_rows` の `reason` は、`RULE`（条件に合う）、`BLANK`（空の行）、`HEAD`（明細より前の行）とする。
- 件数の意味は[ファイルの取込](imports.md#post-imports)と同じとする。

## そのほかの操作

| メソッドとパス | 内容 |
|---|---|
| `PUT /statement-formats/{id}` | 使っていない形式の変更。`POST` と同じ内容を送る |
| `PATCH /statement-formats/{id}` | 名前の変更と、`is_retired` の切り替え |
| `DELETE /statement-formats/{id}` | 使っていない形式の削除 |

## エラー

| `code` | 状態コード | 条件 |
|---|---|---|
| `invalid_file` | 422 | 定義のとおりに読めない行がある。行の番号と理由を返す |
| `invalid_definition` | 422 | 要る項目が無い、または列の番号が範囲の外 |
| `unsupported_file_type` | 422 | テキストとして読めない |
| `supported_by_builtin` | 409 | 組み込みの形式で読める。その形式を返す |
| `format_already_registered` | 409 | 名前が同じか、用途と定義が同じ形式がある |
| `format_in_use` | 409 | 使った形式の定義の変更か、削除 |
