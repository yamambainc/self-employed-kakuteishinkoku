# 申告サービス

決算の取込から、個人の確定申告の書類の出力までを受け持つサービス `filing` の設計です。

## データモデル

テーブルの一覧は[データモデル](data-model/README.md)に書く。

## 流れ

1. [決算の取込](flows/closing-import.md)：決算スナップショットの写しを持ち、新しい版との違いを示す
2. [申告の確定](flows/finalization.md)：申告情報と計算の結果を固定する

## 計算

- [所得税](calculation/income-tax.md)

## 出力

- [書類の出力](output/README.md)：転記の一覧、申告の控え
- [様式の定義](output/forms.md)
- [消費税の欄の割り当て](output/consumption-tax-fields.md)
- [e-Tax データの出力](output/etax-data.md)
- [e-Tax のスキーマ](output/etax-schema.md)

## API と画面

- [API の一覧](api/endpoints.md)
- [画面](../screens/README.md#申告の画面)

## 決算との関係

- 決算の金額は、取り込んだ[決算スナップショット](../books/snapshot/README.md)からだけ得る。
- 決算の金額と設定は変更しない。直すときは、決算サービスで直して取り込み直す。

## 対応していない条件

次のものに当たる年分では、[所得税の書類を出力しない](output/README.md#出力できる状態)。

- [対応しない所得](../../requirements/README.md#対応しないこと)
- 配当控除を除く税額控除
- 外貨建ての証券投資信託の[配当控除](../../tax/other-income/aggregate.md#配当控除)
- [国外に住む親族](../../tax/income-tax/personal-deductions.md#扶養控除)についての控除
- [所得が高い人への追加の課税](../../tax/income-tax/calculation.md#税率)
- 特定非常災害による繰越期間の延長
- 純損失の繰戻しによる還付の請求

入力からは分からないので、利用者に[確認](data-model/filing-year.md#filing_year_confirmation)する。

対応していない所得や控除が入力から分かるときは、計算を止めて理由を示す。0 円として進めない。
修正申告書と更正の請求書は作らない。
