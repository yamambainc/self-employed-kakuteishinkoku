# まとめた取り消しの API

[仕訳帳の画面](../screens/journal.md#まとめた操作)で選んだ仕訳を、1 つのトランザクションでまとめて取り消す API です。

## POST /journal-entries/bulk-reversal

```json
{"entry_ids": ["0199…", "019a…"], "reason": "二重の計上"}
```

- `entry_ids` は 5,000 件までとする。同じ ID は 1 件とみなす。
- `reason` は、すべての反対仕訳に付ける。
- 取り消した結果は、1 件ずつの[取り消し](journal-entries.md#post-journal-entriesidreverse)と同じにする。
- 1 件でも取り消せない仕訳があれば、どれも変えない。
- 計上と、それを決済した仕訳を一緒に送ると、両方を取り消す。送る順番は問わない。
- 応答（200）は、取り消した仕訳の数 `reversed_count` と、未仕訳に戻った取引の数 `transaction_count` とする。

| `code` | 状態コード | 条件 |
|---|---|---|
| `not_found` | 404 | 仕訳が無い |
| `bulk_not_possible` | 409 | 取り消せない仕訳がある。そのすべてを `entries` に返す |

`entries` の要素

| 項目 | 内容 |
|---|---|
| `entry_id`、`entry_no` | 取り消せない仕訳 |
| `code`、`message` | 1 件ずつの取り消しと同じエラーの `code` と文 |
| `managed_by` | `managed_entry` のとき、もとの機能の API |
| `payments` | `has_settlements` のとき、一緒に取り消さない決済の仕訳 |

## POST /journal-entries/bulk-reversal/check

取り消す前に、取り消せない仕訳を確かめる。`entry_ids` だけを送り、何も変えない。

- 応答（200）の `obstacles` は、上の `entries` と同じ形とする。
- `transaction_count` は、取り消せる仕訳だけを取り消したときに、未仕訳に戻る取引の数とする。
