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

- 口座への入金では、`transaction_id` を指定する。
- 現金の受取では、`transaction_id` を省き、`cash_account_code` に入金した科目を指定する。
- 貸倒れだけの消込では、`transaction_id` と `cash_account_code` の両方を省く。`cash_amount` はすべて 0 とする。
- `fee_is_discount` を `true` にすると、振込手数料を売上の値引きとして計上する。
- 発生日が帳簿の開始日より前の請求を貸倒れにするときは、`bad_debt_tax_category_code` を必須とする。売上の税区分が、帳簿から分からないため。
- `extra_lines` には、請求より多い入金の相手科目を入れる。
- 応答（201）は、消込、作られた仕訳、請求ごとの残高とする。

| `code` | 状態コード | 条件 |
|---|---|---|
| `cash_amount_mismatch` | 422 | 割り当てと `extra_lines` の合計が、入金の額と違う |
| `over_allocated` | 422 | 割り当てが請求の残高を超える |
| `settled_before_accrual` | 422 | `settled_on` が、請求の発生日より前である |
| `not_a_receipt` | 422 | 取引が入金でない |
| `invalid_cash_account` | 422 | `cash_account_code` が売掛金か、明細を取り込む口座である |
| `possible_duplicate` | 409 | 同じ動きを表す可能性がある、登録済みの仕訳がある。[取引の仕訳](transactions.md#post-transactionsidposting)と同じ方法で確認を送る |
| `already_posted` | 409 | 入金の取引に有効な仕訳がある |
| `invoice_voided` | 409 | 請求が取り消されている |
| `year_closed` | 409 | `settled_on` の年分が締められている |

## POST /settlements/{id}/void

`reason` を送る。処理は[取り消し](../flows/settlement.md#取り消し)に書く。
