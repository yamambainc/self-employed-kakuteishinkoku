# 仕訳の API

仕訳を登録、訂正、検索する API です。複数の仕訳は、[まとめた取り消しの API](bulk-reversal.md)で取り消します。制約は[仕訳](../data-model/journal.md)に書きます。

## POST /journal-entries

```json
{
  "entry_date": "2026-04-10",
  "kind": "NORMAL",
  "description": "技術書の購入",
  "lines": [
    {"side": "DEBIT", "account_code": "books", "amount": 3300, "tax_category_code": "purchase_taxable_standard", "invoice_status": "QUALIFIED"},
    {"side": "CREDIT", "account_code": "owner_contribution", "amount": 3300}
  ],
  "document_ids": ["0199…"]
}
```

- 年分は `entry_date` から決める。
- `kind` は `NORMAL` か `ADJUSTMENT` だけを受け付ける。
- 消費税の精算の仕訳を利用者が登録するときは、`kind` を `ADJUSTMENT`、`adjustment_type` を `CONSUMPTION_TAX` とし、`target_year` を必須とする。
  - 償却と按分の `adjustment_type` は受け付けない。[決算の仕訳の API](fiscal-years.md#getpost-fiscal-yearsyearadjustments種類)だけで作る。
- `tax_category_code` を省くと、科目の既定の税区分を使う。費用の貸方と収益の借方では、返品と値引きの税区分にする。資産の貸方では、既定を使わない。
- 未払金などを支払う行には、計上した仕訳行の ID を `settles_line_id` に入れる。
- `tax_amount` を省くと、税込の額から計算した値を入れる。
- 税抜経理の年分でも、売上と仕入の行は税込の額で送る。`books` が、本体と消費税の行に分ける。
  - 応答では、本体の行の `gross_amount` に税込の額を、消費税の行の `tax_parent_line_no` に本体の行の番号を入れる。
- 応答（201）は、`entry_no` と作られた行を含む仕訳とする。

| `code` | 状態コード | 条件 |
|---|---|---|
| `unbalanced_entry` | 422 | 借方と貸方の合計が違う |
| `unknown_account` | 422 | 科目が無い、または使えない |
| `tax_rule_missing` | 422 | `tax_date` の消費税率が無い |
| `tax_date_year_mismatch` | 422 | 売上または仕入の行の `tax_date` が、`entry_date` と違う年である |
| `adjustment_type_not_allowed` | 422 | 利用者が登録できない種類の `adjustment_type` である |
| `tax_category_required` | 422 | 既定の税区分が無い収益か費用の科目で、税区分を省いた |
| `tax_not_applicable` | 422 | 課税でない行に消費税額がある、または課税仕入でない行に `invoice_status` がある |
| `tax_amount_too_large` | 422 | 消費税額が行の金額より大きい |
| `not_allowed_by_setting` | 422 | 年分の設定で使えない |
| `before_book_start` | 422 | 帳簿の開始日より前である |
| `document_not_usable` | 422 | 証憑が無い、または無効にしてある |
| `invalid_settlement_line` | 422 | `settles_line_id` の行が、同じ科目で残りのある計上でない、または残りより多く支払う |
| `year_not_found` | 422 | 年分を作成していない |
| `year_closed` | 409 | 年分が締められている |

## POST /journal-entries/{id}/correct

`reason` と、正しい内容の `entry` を送る。応答は、反対仕訳と新しい仕訳の 2 つとする。

- 取引に対応する仕訳では、新しい仕訳が取引に対応する。
- `entry_date` を別の年分に変えられる。両方の年分が `OPEN` でなければならない。

## POST /journal-entries/{id}/reverse

`reason` を送る。応答は反対仕訳とする。

両方に共通のエラー

| `code` | 状態コード | 条件 |
|---|---|---|
| `already_reversed` | 409 | すでに打ち消されている |
| `managed_entry` | 409 | 請求、消込、償却などが作った仕訳である。もとの機能の API を返す |
| `has_settlements` | 409 | `settles_line_id` で指されている。指している仕訳を返す |
| `year_closed` | 409 | 年分が締められている |

## POST /journal-entries/document-handling

ファイルの無い経費の、[証憑の扱い](../data-model/journal.md#document_handling)をまとめて決める。

```json
{"entry_ids": ["0199…", "019a…"], "handling": "NONE", "reason": "自動販売機で購入"}
```

- `handling` は `PAPER` か `NONE` とする。`null` を送ると、決まっていない状態に戻す。
- `reason` は、`NONE` では必須とし、ほかでは送れない。
- 1 件でも変えられない仕訳があれば、どれも変えない。
- 応答（200）の `changed_count` は、扱いが変わった仕訳の数とする。

| `code` | 状態コード | 条件 |
|---|---|---|
| `not_found` | 404 | 仕訳が無い |
| `document_handling_not_needed` | 409 | 証憑が付いているか、対象でない仕訳がある。その仕訳の `entry_ids` を返す |
| `year_closed` | 409 | 年分が締められている |

## 検索

`GET /journal-entries` の条件は、すべて組み合わせられる。

| 項目 | 内容 |
|---|---|
| `from`、`to` | 取引日の範囲 |
| `min_amount`、`max_amount` | 仕訳行の金額の範囲 |
| `partner_id`、`account_code`、`account_category` | 取引先、科目、科目の分類 |
| `posted_from`、`posted_to` | 入力日時の範囲 |
| `has_document` | 証憑の有無 |
| `document_status` | [証憑の状態](#証憑の状態) |
| `actor` | 登録した主体 |
| `q` | 摘要の部分一致 |
| `effective_only` | 打ち消された仕訳と反対仕訳を除く |

- 応答の仕訳には、取引、明細、証憑、打ち消した仕訳の ID を含める。

## 証憑の状態

応答の仕訳の `document_status` に、証憑の状態を入れる。

| `document_status` | 意味 |
|---|---|
| `NOT_REQUIRED` | [扱いを決める対象](../data-model/journal.md#document_handling)でなく、証憑も無い |
| `ATTACHED` | 有効な証憑が結び付いている |
| `PAPER` | 紙で保管している |
| `NONE` | 領収書は無い。理由を `no_document_reason` に入れる |
| `UNDECIDED` | 決まっていない |
