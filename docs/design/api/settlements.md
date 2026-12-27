# 消込の API

入金を請求に割り当てる API です。処理は[売掛金の消込](../flows/settlement.md)に書きます。

## POST /settlements

```json
{
  "transaction_id": "0199…",
  "settled_on": "2026-05-29",
  "allocations": [
    {
      "invoice_id": "0198…",
      "cash_amount": 98790,
      "withholding_amount": 10210,
      "fee_amount": 1000,
      "bad_debt_amount": 0
    }
  ],
  "extra_lines": []
}
```

- 例は、110,000 円の請求に対して、源泉徴収と手数料を引いた 98,790 円が入金された場合。
- `transaction_id` を省くときは、`cash_account_code` に入金した科目を指定する。
- `extra_lines` には、請求より多い入金の相手科目を入れる。
- 応答は、消込、作られた仕訳、請求ごとの残高とする。状態コードは 201 とする。

| `code` | 状態コード | 条件 |
|---|---|---|
| `cash_amount_mismatch` | 422 | 割り当てと `extra_lines` の合計が、入金の額と違う |
| `over_allocated` | 422 | 割り当てが請求の残高を超える |
| `already_posted` | 409 | 入金の取引に有効な仕訳がある |
| `invoice_voided` | 409 | 請求が取り消されている |
| `year_closed` | 409 | 入金日の年分が締められている |

## POST /settlements/{id}/void

`reason` を送る。処理は[取り消し](../flows/settlement.md#取り消し)に書く。
