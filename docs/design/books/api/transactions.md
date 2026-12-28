# 取引の API

取引を探し、仕訳し、明細を結び付ける API です。制約は[取引と明細の結び付け](../data-model/transactions.md)に書きます。

## GET /transactions

条件は組み合わせられる。

| 項目 | 内容 |
|---|---|
| `status` | `unposted`、`posted` |
| `source_id` | 取込元 |
| `from`、`to` | 日付の範囲 |
| `min_amount`、`max_amount` | 金額の範囲 |
| `q` | 相手の名前と摘要、結び付いた利用明細の店名の部分一致 |

- 応答には、`status` ごとの全体の件数を含める。

## GET /transactions/{id}/suggestions

```json
{
  "suggestions": [
    {
      "reason": "RULE",
      "title": "通信費",
      "reason_detail": "ルール「通信費」に一致",
      "lines": [
        {"side": "DEBIT", "account_code": "communication", "amount": 5500, "tax_category_code": "purchase_taxable_standard"},
        {"side": "CREDIT", "account_code": "ordinary_deposit", "amount": 5500}
      ]
    }
  ],
  "existing_entry_candidates": []
}
```

- `withholding` には、源泉徴収された後の額と思われるときに、[もとの請求の額](../flows/settlement.md#入金と請求)を入れる。
- 並び順と `reason` の種類は[候補の作り方](../flows/posting.md#候補の作り方)に従う。

## POST /transactions/{id}/posting

次のどちらかを送る。

- 新しい仕訳：`entry` に、[仕訳の登録](journal-entries.md#post-journal-entries)と同じ内容を入れる。`kind` は送らない。
- 登録済みの仕訳との対応：`existing_entry_id` を入れる。

| `code` | 状態コード | 条件 |
|---|---|---|
| `already_posted` | 409 | 有効な仕訳がある |
| `possible_duplicate` | 409 | 同じ動きを表す可能性がある、登録済みの仕訳がある。候補を返す |
| `source_amount_mismatch` | 422 | 明細の科目と金額が仕訳に無い |
| `entry_date_year_mismatch` | 422 | 仕訳の取引日が、明細と違う年である |

- `possible_payment`（409）は、計上済みの未払金などと同じ額の出金を、経費にするときに返す。確認の送り方は `possible_duplicate` と同じとする。
- `possible_fixed_asset`（409）は、[固定資産かもしれない経費](../data-model/fixed-assets.md#固定資産かもしれない経費)のときに返す。理由を `asset_review.reason` に入れて送れば登録できる。
- `possible_duplicate` は、利用者が確認したうえで `acknowledged_entry_ids` に候補の ID を入れて送れば登録できる。

## POST /transactions/{id}/posting/release

仕訳を取り消さずに、取引と仕訳の対応だけを外す。

- `existing_entry_id` で対応させた仕訳だけに使える。取引から作った仕訳では `entry_created_from_transaction`（409）とし、取り消しを案内する。
- 年分が締められていれば `year_closed`（409）とする。

## GET /source-lines/{id}/link-candidates

`DETAIL` の明細に結び付ける取引の候補を返す。

- 親の取込元の取引のうち、向きが同じものを、`from` から `to` までのすべてについて返す。
- 次の順に並べる。
  1. 承認番号が同じ
  2. 金額の差が小さい
  3. 日付の差が小さい
- `DETAIL` でない明細では `not_linkable`（422）とする。

## POST /source-lines/{id}/link

`transaction_id` を送り、`DETAIL` の明細を取引に結び付ける。

- 応答に、明細と取引の日付の差と金額の差を含める。

| `code` | 状態コード | 条件 |
|---|---|---|
| `already_linked` | 409 | 有効な結び付けがある |
| `source_not_parent` | 422 | 取引が、明細の親の取込元のものでない |

## POST /transactions/{id}/merge

`other_transaction_id` を送り、もう一方の口座の取引をまとめる。

| `code` | 状態コード | 条件 |
|---|---|---|
| `both_posted` | 409 | 両方に仕訳がある |
| `same_source` | 422 | 同じ取込元の取引である |
| `same_direction` | 422 | 入金と出金の組でない |
| `crosses_year` | 422 | 2 つの取引の年が違う |
| `already_merged` | 409 | どちらかが、ほかの取引とまとめてある |

- 仕訳がある方の取引を残し、もう一方をまとめる。応答は、残した取引とする。
- 片方に仕訳があるときは、もう一方の口座の科目が仕訳に無ければ `source_amount_mismatch` とする。先に仕訳を訂正する。
