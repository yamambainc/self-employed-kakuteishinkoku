# データモデル

SQLite に持つテーブルと、データベースで守る制約です。
列は実装に要る主なものだけを書きます。型と索引の正本は、マイグレーションとします。

- [税マスタ](tax-master.md)
- [年分と設定](tax-year.md)
- [申告情報](filing-inputs.md)
- [繰越損失](loss-carryovers.md)
- [勘定科目と取引先](accounts.md)
- [明細の取込](source-lines.md)
- [取引と明細の結び付け](transactions.md)
- [仕訳](journal.md)
- [売掛金](receivables.md)
- [固定資産](fixed-assets.md)
- [証憑](documents.md)

## 全体の関係

```mermaid
erDiagram
  import_source ||--o{ source_line : has
  source_line ||--o{ transaction_link : has
  transaction ||--o{ transaction_link : has
  transaction ||--o{ transaction_posting : has
  journal_entry ||--o{ transaction_posting : has
  journal_entry ||--|{ journal_line : has
  account ||--o{ journal_line : has
  tax_year ||--o{ journal_entry : has
  journal_entry ||--o{ document_link : has
  document ||--o{ document_link : has
  invoice ||--o{ settlement_allocation : has
  settlement ||--|{ settlement_allocation : has
  journal_entry ||--o| settlement : has
  fixed_asset ||--o{ depreciation : has
```

## 共通の決まり

- 金額は整数の円で持つ。列名は `_amount` で終える。
- 率は整数の分子と分母で持つ。浮動小数点数は使わない。
- 日付は `YYYY-MM-DD` の文字列で持ち、実在する日付だけを `CHECK` で許す。
- 日時は UTC で持ち、画面と書類では日本時間で表示する。
- 主キーは UUIDv7 とする。オフラインの環境どうしでデータを戻しても衝突しないため。
- 適用期間は `valid_from` と `valid_to` で持ち、両端の日を含む。終わりが決まっていないものは `9999-12-31` とする。
- 仕訳、明細、証憑の行は、物理的に削除しない。

## 変更の履歴

仕訳の訂正は[仕訳](journal.md)の仕組みで残す。
取引先、請求、固定資産、証憑の検索項目、申告情報の変更は `audit_log` に残す。

| 列 | 内容 |
|---|---|
| `table_name`、`row_id` | 変更した行 |
| `action` | 作成、変更、無効化 |
| `before_json`、`after_json` | 変更の前後の内容 |
| `actor` | 操作した主体。値は[API の共通の規約](../api/README.md#操作した主体)に従う |
| `occurred_at` | 日時 |

- 業務の行と同じトランザクションで書く。
- `UPDATE` と `DELETE` をトリガーで拒否する。
