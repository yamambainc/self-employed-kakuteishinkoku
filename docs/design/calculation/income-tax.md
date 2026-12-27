# 所得税

決算の結果と申告情報から、確定申告書の金額を求める計算です。
計算の順序と式の正本は[所得税の計算の流れ](../../tax/income-tax/calculation.md)です。

## 計算の段階

それぞれの段階を、入力と結果が決まる関数にする。

| 段階 | 入力 | 決まり |
|---|---|---|
| 事業所得 | 損益計算書、設定 | [青色申告特別控除](../../tax/blue-return/special-deduction.md)、[白色申告](../../tax/white-return/rules.md) |
| 総合課税の所得 | `other_income` | [総合課税の所得](../../tax/other-income/aggregate.md) |
| 分離課税の所得 | `other_income` | [分離課税の所得](../../tax/other-income/separate.md) |
| 損益通算と繰越 | 各所得、`loss_carryover` | [損失](../../tax/income-tax/losses.md) |
| 所得控除 | `deduction_item`、`family_member`、合計所得金額 | [人に関する控除](../../tax/income-tax/personal-deductions.md)、[保険料などの控除](../../tax/income-tax/insurance-and-other-deductions.md)、[基礎控除](../../tax/income-tax/basic-deduction.md) |
| 税額 | 課税所得 | [計算の流れ](../../tax/income-tax/calculation.md) |
| 納付額 | 税額、源泉徴収税額、予定納税額 | [源泉徴収](../../tax/income-tax/withholding.md) |

- 事業所得の段階は、決算書の値をそのまま受け取る。申告書のために計算し直さない。
- 合計所得金額を先に確定してから、所得控除を計算する。控除の額が合計所得金額で変わるため。

## 青色申告特別控除

- 控除の上限額は、年分、`submission_method`、`electronic_books`、帳簿の条件の組み合わせで、税マスタから引く。
- 満たしていない条件と、その条件を満たしたときの控除額を画面に示す。
- 期限までに提出するかどうかは app には分からない。期限内に提出する前提で計算し、期限を画面に示す。
- 書類の PDF を印刷して出す年分は `PAPER` とする。

## 設定ごとの違い

- 白色の年は、青色申告特別控除を計算しない。
- 専従者は、青色では支払った給与、白色では専従者控除として計算する。
- 繰越損失は、発生した年分の `return_type` によって使える範囲を変える。

## 検算

計算のたびに次の条件を確かめ、合わなければ書類を出力しない。

- 決算書または収支内訳書の所得金額と、申告書の事業所得の金額が一致する
- 決算書の売上と、申告書の事業の収入金額が一致する
- 控除の内訳の合計と、合計の欄が一致する
- 第三表を使う年分では、第三表の税額と第一表の税額が一致する
