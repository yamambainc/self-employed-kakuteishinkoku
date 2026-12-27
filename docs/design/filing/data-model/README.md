# 申告サービスのデータモデル

`filing` の SQLite に持つテーブルと、データベースで守る制約です。
列は実装に要る主なものだけを書きます。型と索引の正本は、マイグレーションとします。
列の型と履歴は[データの決まり](../../shared/data-conventions.md)に従います。

- [年分と設定](filing-year.md)
- [取り込んだ決算](closing-import.md)
- [申告情報](filing-inputs.md)
- [繰越損失](loss-carryovers.md)
- [計算の記録](calculation-run.md)

## 全体の関係

```mermaid
erDiagram
  filing_year ||--o{ closing_import : has
  filing_year ||--o{ other_income : has
  filing_year ||--o{ deduction_item : has
  filing_year ||--o{ family_member : has
  filing_year ||--o{ calculation_run : has
  closing_import ||--o{ calculation_run : has
  calculation_run ||--o{ loss_carryover : has
  loss_carryover ||--o{ loss_carryover_usage : has
  document ||--o{ document_link : has
  other_income ||--o{ document_link : has
  deduction_item ||--o{ document_link : has
  loss_carryover ||--o{ document_link : has
  document ||--o| generated_report : has
  closing_import ||--o{ generated_report : has
  calculation_run |o--o{ generated_report : has
```

## 履歴と検査

- 申告情報、設定、過去の損失の変更は `audit_log` に残す。
- 起動時とバックアップの前に、参照先の有無、取り込んだ決算のハッシュ、証憑のファイルの有無を検査する。

## 証憑

オブジェクトストレージのファイルは、[`document`](../../shared/documents.md#document) を通して参照する。

| データ | ファイル | たどり方 |
|---|---|---|
| 申告情報 | 控除証明書、事業以外の所得の書類 | `document_link` |
| 繰越損失 | 前年までの申告書の控え | `document_link` |
| 計算の結果と、取り込んだ決算 | 保存した `.xtx` と控え | [`generated_report`](calculation-run.md#generated_report) → `document` |
