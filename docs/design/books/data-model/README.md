# 決算サービスのデータモデル

`books` の SQLite に持つテーブルと、データベースで守る制約です。
列は実装に要る主なものだけを書きます。型と索引の正本は、マイグレーションとします。
列の型と履歴は[データの決まり](../../shared/data-conventions.md)に従います。

- [年分と設定](fiscal-year.md)
- [勘定科目と取引先](accounts.md)
- [明細の取込](source-lines.md)
- [取引と明細の結び付け](transactions.md)
- [仕訳](journal.md)
- [売掛金](receivables.md)
- [固定資産](fixed-assets.md)
- [決算書の内訳](statement-details.md)
- [決算スナップショット](../snapshot/README.md#closing_snapshot)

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
  fiscal_year ||--o{ journal_entry : has
  fiscal_year ||--o{ closing_snapshot : has
  journal_entry ||--o{ document_link : has
  document ||--o{ document_link : has
  invoice ||--o{ settlement_allocation : has
  settlement ||--|{ settlement_allocation : has
  journal_entry ||--o| settlement : has
  fixed_asset ||--o{ depreciation : has
```

## 履歴と検査

- 仕訳、明細、証憑の行は、物理的に削除しない。
- 仕訳の訂正は[仕訳](journal.md)の仕組みで残す。取引先、請求、固定資産、内訳、証憑の検索項目の変更は `audit_log` に残す。
- 起動時、締め、バックアップの前に、仕訳の貸借、参照先の有無、取引と仕訳の対応、証憑のファイルの有無を検査する。

## 証憑

- [証憑](../../shared/documents.md)は、仕訳、請求、固定資産、内訳に結び付ける。
- 扱うのは、事業の取引の証憑、取込元のファイル、締めたときに[保存する帳簿](../output/ledgers.md)だけとする。控除証明書などの個人の書類は扱わない。
