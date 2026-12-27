# API の規約

画面と外部の API クライアントが使う、JSON の HTTP API の共通の決まりです。
個々の入出力の型の正本は、各サービスの FastAPI が出す OpenAPI の定義とします。

## パスと値

- パスは `/api/<サービス名>/v1` で始める。サービスの中でも、入口を通したときと同じパスにする。
- 金額は JSON の整数（文字列と小数は誤り）、率は `{"num": 1, "den": 3}`、日付は `YYYY-MM-DD` とする。
- 知らない項目が入力にあれば誤りとする。
- 一覧は `cursor` と `limit` で区切る。`limit` の既定は 50、上限は 200 とする。
- 画面だけの API は作らない。

## 重複した登録の防止

- 登録と変更の `POST` は、`Idempotency-Key` ヘッダを必須とする。
- 同じキーで同じ内容なら、最初の結果を返す。内容が違えば `409` とする。
- キーと結果は、業務の書き込みと同じトランザクションで保存する。

## 登録前の確認

- 帳簿や申告の金額を変える `POST` は、`?dry_run=true` を受け付ける。対象は、各サービスの API の一覧に書く。
- 検査をすべて行い、作られる内容と警告を返す。何も保存しない。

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
| 400 | 形式の誤り。`detail` は、直し方が分かる日本語の文とする | `invalid_request` |
| 404 | 対象が無い | `not_found` |
| 409 | 今の状態と合わない | `year_closed`、`already_posted`、`possible_duplicate`、`idempotency_conflict` |
| 422 | 業務の決まりに合わない | `unbalanced_entry`、`tax_rule_missing`、`unsupported_format` |
| 503 | 要る接続先が止まっている | `object_store_unavailable` |

- `gateway` が返す接続元の拒否（403）と転送先の停止（502）も、この形式にする。`code` は `origin_not_allowed`、`service_unavailable` とする。
- 入力の誤りは、見つかったものをすべて `errors` に入れる。
- FastAPI の既定の検証エラーも、この形式に変換する。
- `code` は変えない。クライアントが判定に使うため。
