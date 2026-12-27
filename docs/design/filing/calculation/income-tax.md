# 所得税

[取り込んだ決算](../data-model/closing-import.md)と[申告情報](../data-model/filing-inputs.md)から、確定申告書の金額を求める計算です。
計算の順序と式の正本は[所得税の計算の流れ](../../../tax/income-tax/calculation.md)です。

## 計算の段階

それぞれの段階を、入力と結果が決まる関数にする。

| 段階 | 入力 | 決まり |
|---|---|---|
| 事業所得 | 決算の控除前の所得、決算と申告の設定、`family_member` | [青色申告特別控除](../../../tax/blue-return/special-deduction.md)、[白色申告](../../../tax/white-return/rules.md) |
| 総合課税の所得 | `other_income` | [総合課税の所得](../../../tax/other-income/aggregate.md) |
| 分離課税の所得 | `other_income` | [分離課税の所得](../../../tax/other-income/separate.md) |
| 損益通算と繰越 | 各所得、[繰越損失](../data-model/loss-carryovers.md) | [損失](../../../tax/income-tax/losses.md) |
| 所得控除 | `deduction_item`、`family_member`、合計所得金額 | [人に関する控除](../../../tax/income-tax/personal-deductions.md)、[保険料などの控除](../../../tax/income-tax/insurance-and-other-deductions.md)、[基礎控除](../../../tax/income-tax/basic-deduction.md) |
| 税額 | 課税所得、配当所得 | [計算の流れ](../../../tax/income-tax/calculation.md)、[配当控除](../../../tax/other-income/aggregate.md#配当控除) |
| 納付額 | 税額、決算とほかの所得の源泉徴収税額、予定納税額 | [源泉徴収](../../../tax/income-tax/withholding.md) |

- 事業所得の段階は、決算の控除前の所得から、青色の年は青色申告特別控除、白色の年は事業専従者控除を引く。
  - 青色か白色かは、決算の `return_type` で決める。
- 青色の年の専従者給与は、決算の所得にもう含まれている。ここでは引かない。
- 合計所得金額を先に確定してから、所得控除を計算する。控除の額が合計所得金額で変わるため。

## 青色申告特別控除

- 控除の上限額は、年分、`submission_method`、`electronic_books`、決算の帳簿の条件（複式簿記、貸借の一致）の組み合わせで、税マスタから引く。
- 満たしていない条件と、その条件を満たしたときの控除額を画面に示す。
- 期限内に提出する前提で計算し、期限を画面に示す。
- 申告書の記帳の区分は、`electronic_books` が `SUPERIOR` なら 1、ほかは 2 とする。
- `electronic_books` が `SUPERIOR` の年分で、決算の最初の仕訳の入力が、年の始めから[通常かかる期間](../../../tax/blue-return/electronic-books.md#優良な電子帳簿の要件)を過ぎていれば、条件に合わない可能性を示す。
- 書類の PDF を印刷して出す年分は `PAPER` とする。

## 損失の繰越

1. その年の所得を、決められた順序で損益通算する
2. 前の年分までの繰越損失のうち、期限内のものを、[決められた順序](../../../tax/income-tax/losses.md#差し引く順序)で差し引く
3. 控除しきれない損失を、種類ごとに翌年への繰越として結果に残す

- 差し引いた額は、発生した年分ごとに結果に残す。第四表の行に対応させるため。
- 繰り越すには、期限までの提出と、その後の毎年の申告が要ることを画面に示す。

## 検算

計算のたびに次の条件を確かめる。合わないときは、[所得税の書類を出力しない](../output/README.md#出力できる状態)。

- 決算書または収支内訳書の所得金額と、申告書の事業所得の金額が一致する
- 決算の売上と、申告書の事業の収入金額が一致する
- 専従者の給料と賞与の合計と、決算の専従者給与が一致する
- 控除の内訳の合計と、合計の欄が一致する
- 第四表の翌年への繰越額と、繰越損失の残りが一致する
- 分離課税の所得がある年分では、第三表または第四表の税額と第一表の税額が一致する
