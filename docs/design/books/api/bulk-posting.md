# まとめた仕訳の API

同じ相手の未仕訳の取引を探し、一度に仕訳する API です。処理は[まとめた仕訳](../flows/bulk-posting.md)に書きます。

## GET /transaction-groups

相手の名前と、入金か出金かごとに、未仕訳の取引の件数、合計、期間を返す。

- `from` と `to` で、日付の範囲を絞れる。
- `by` は、まとめた手がかりとする。`NAME`（相手の名前）か、`DESCRIPTION`（全く同じ摘要）が入る。
- 相手の名前も摘要も無い取引は、件数だけを `unnamed_count` に入れる。

## GET /transaction-groups/transactions

`by`、`name`、`direction` を送り、1 つの相手の取引を古い順に返す。

- 件数は 500 件までとし、全体の件数を `total` に入れる。
- `obstacle` に、[まとめて仕訳できない理由](../flows/bulk-posting.md#対象の取引)を入れる。
- `template` に、科目などの[初めの値](../flows/bulk-posting.md#初めの値)を入れる。

## POST /transactions/bulk-posting

```json
{
  "transaction_ids": ["01a2…", "01a3…"],
  "account_code": "supplies",
  "invoice_status": "QUALIFIED",
  "rule": {"auto_post": false}
}
```

- `transaction_ids` は 500 件までとする。1 つのトランザクションが長くなることを防ぐため。
- `description` を省くと、取引ごとの相手の名前を摘要にする。
- 事業で使う割合は、`business_num` と `business_den` で送る。
- 固定資産でないと確かめた経費では、理由を `asset_review.reason` に入れる。
- `rule` を省くと、仕訳ルールを作らない。
- `dry_run=true` では、作られる仕訳だけを返す。

| `code` | 状態コード | 条件 |
|---|---|---|
| `bulk_not_possible` | 409 | 対象にできない取引がある。`transactions` に、取引ごとの理由を入れる |
| `possible_fixed_asset` | 409 | [固定資産かもしれない経費](../data-model/fixed-assets.md#固定資産かもしれない経費)がある。`items` に経費を、`transactions` に取引を入れる |
| `rule_overlap` | 409 | 自動で確定するルールが既に当てはまる |
| `mixed_transactions` | 422 | 相手の名前か、入金と出金が違う取引がある。名前が無い取引がある |
| `unknown_transaction` | 422 | 無い取引がある |
| `ratio_not_applicable` | 422 | 割合を指定できない科目である |
| `invalid_rule` | 422 | 割合か控除の根拠を送り、自動で確定するルールを作ろうとした |

- 仕訳の内容の誤りは、[仕訳の登録](journal-entries.md#post-journal-entries)と同じ `code` で返す。`transactions` に、誤りがあった取引を入れる。
