# API

画面と外部の API クライアントが使う、JSON の HTTP API です。
個々の入出力の型の正本は、FastAPI が出す OpenAPI の定義とします。

- [API の一覧](endpoints.md)
- [取込](imports.md)
- [取引](transactions.md)
- [仕訳](journal-entries.md)
- [消込](settlements.md)
- [年分と書類](tax-years.md)

## 共通の規約

- パスは `/api/v1` で始める。
- 金額は JSON の整数（文字列と小数は誤り）、率は `{"num": 1, "den": 3}`、日付は `YYYY-MM-DD` とする。
- 知らない項目が入力にあれば誤りとする。書き間違いに気付けるようにするため。
- 一覧は `cursor` と `limit` で区切る。`limit` の既定は 50、上限は 200 とする。
- 画面だけの API は作らない。画面でできる操作は、すべて API で行える。

## 重複した登録の防止

- 登録と変更の `POST` は、`Idempotency-Key` ヘッダを必須とする。
- 同じキーで同じ内容なら、最初の結果を返す。内容が違えば `409` とする。
- キーと結果は、業務の書き込みと同じトランザクションで保存する。
- 通信の失敗のあとに、クライアントが安全に再送できるようにするため。

## 登録前の確認

- 仕訳、取引の仕訳、消込、決算の仕訳の `POST` は、`?dry_run=true` を受け付ける。
- 検査をすべて行い、作られる仕訳と警告を返す。何も保存しない。

## 操作した主体

- 画面は `X-Actor: ui`、外部のクライアントは `X-Actor: client:<名前>` を付ける。無ければ `client:unknown` とする。
- 自動の確定は `rule:<ルールの ID>`、移行や復元は `system` とする。
- 記録のための値で、権限の判定には使わない。

## エラー

形式は [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) の `application/problem+json` とする。

```json
{
  "type": "/problems/unbalanced-entry",
  "title": "借方と貸方の合計が一致しません",
  "status": 422,
  "code": "unbalanced_entry",
  "errors": [{"pointer": "/lines", "detail": "差額 500 円"}]
}
```

| 状態コード | 意味 | `code` の例 |
|---|---|---|
| 400 | 形式の誤り | `invalid_request` |
| 403 | 許可していない接続元 | `origin_not_allowed` |
| 404 | 対象が無い | `not_found` |
| 409 | 今の状態と合わない | `year_closed`、`already_posted`、`possible_duplicate`、`idempotency_conflict` |
| 422 | 業務の決まりに合わない | `unbalanced_entry`、`tax_rule_missing`、`unsupported_format` |
| 503 | オブジェクトストレージに接続できない | `object_store_unavailable` |

- 入力の誤りは、見つかったものをすべて `errors` に入れる。
- FastAPI の既定の検証エラーも、この形式に変換する。
- `code` は変えない。クライアントが判定に使うため。
