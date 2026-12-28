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
  document ||--o| import_file : has
  import_source ||--o{ import_file : has
  import_file ||--o{ source_line_origin : has
  source_line ||--|{ source_line_origin : has
  import_source ||--o{ source_line : has
  source_line ||--o{ transaction_link : has
  transaction ||--o{ transaction_link : has
  transaction ||--o{ transaction_posting : has
  journal_entry ||--o{ transaction_posting : has
  journal_entry ||--|{ journal_line : has
  account ||--o{ journal_line : has
  fiscal_year ||--o{ journal_entry : has
  fiscal_year ||--o{ closing_snapshot : has
  fiscal_year ||--o{ inventory_adjustment : has
  journal_entry ||--o{ document_link : has
  journal_entry ||--o| document_handling : has
  journal_entry ||--o| asset_review : has
  document ||--o{ document_link : has
  invoice ||--o{ document_link : has
  fixed_asset ||--o{ document_link : has
  statement_detail ||--o{ document_link : has
  closing_snapshot ||--o{ document_link : has
  invoice ||--o{ settlement_allocation : has
  settlement ||--|{ settlement_allocation : has
  journal_entry ||--o| settlement : has
  fixed_asset ||--o{ depreciation : has
```

## 履歴と検査

- 仕訳、明細、証憑の行は、物理的に削除しない。削除と、内容を変える更新は、トリガーで拒否する。
  - 科目の分類、取込元の科目、取込の記録など、帳簿の意味を決める列も同じとする。
- 仕訳の訂正は[仕訳](journal.md)の仕組みで残す。取引先、請求、固定資産、内訳、証憑の検索項目、[証憑の扱い](journal.md#document_handling)の変更は `audit_log` に残す。
- 起動時、締めの前、バックアップの後に、仕訳の貸借、参照先の有無、反対仕訳の内容、取引と仕訳の対応、証憑のファイルの有無を検査する。

## 証憑

オブジェクトストレージのファイルは、[`document`](../../shared/documents.md#document) を通して参照する。

| データ | ファイル | たどり方 |
|---|---|---|
| 明細 | 取込元のファイル | `source_line_origin`（行の番号も持つ）→ `import_file` → `document` |
| 取引 | 取込元のファイル | `transaction_link` → 明細 |
| 仕訳 | 領収書、請求書など | `document_link` |
| 取引から作った仕訳 | 取込元のファイル | `transaction_posting` → 取引 |
| 請求、固定資産、内訳 | 請求書の控え、契約書など | `document_link` |
| 決算スナップショット | 締めたときに保存した帳簿 | `document_link` |

- 扱うのは、事業の取引の証憑、取込元のファイル、締めたときに[保存する帳簿](../output/ledgers.md)だけとする。控除証明書などの個人の書類は扱わない。
