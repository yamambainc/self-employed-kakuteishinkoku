# 申告情報

決算に含まれない個人の情報を、年分ごとに登録するテーブルです。確定申告書の計算と、書類の見出しに使います。

| テーブル | 内容 | 主な列 |
|---|---|---|
| `taxpayer_profile` | 氏名、住所、納税地、生年月日、職業、電話番号、提出先の税務署、還付金の受取口座、利用者識別番号、住民税と事業税に関する事項 | 年分ごとに 1 行 |
| `business_profile` | 屋号、業種、事業所の所在地と電話番号、加入団体、依頼税理士、本年中における特殊事情 | 年分ごとに 1 行 |
| `other_income` | 事業以外の所得 | `kind`、`payer_name`、`revenue_amount`、`expense_amount`、`withheld_amount`、`detail_json` |
| `deduction_item` | 保険料、寄附金、医療費などの控除 | `kind`、`payee_name`、`paid_amount`、`detail_json` |
| `family_member` | 配偶者、扶養親族、事業専従者 | `relation`、`birth_date`、`income_amount`、`disability`、`lives_together`、`role`、専従者の `worked_months`、`salary_amount`、`bonus_amount`、`withheld_amount` |
| `unpaid_withholding` | 未納付の源泉徴収税額の、決算からの修正 | `closing_partner_ref`、`remaining_amount` |
| `tax_prepayment` | 所得税の予定納税 | `amount` |

- `business_profile` を申告の情報とするのは、書類の見出しだけに使い、決算の金額に影響しないため。
- 前年までの損失は[繰越損失](loss-carryovers.md)に登録する。
- 予定納税の `amount` には、納めた額ではなく、通知された額を入れる。

## 決まり

- どの行も `year` を持ち、`filing_year` を参照する。`FINALIZED` の年分への変更はトリガーで拒否する。
- `kind` ごとに要る項目は、`detail_json` の型として定義し、保存の前に検査する。
  - 控除の種類ごとの項目は改正で変わり、列にすると過去の年分の形も変わるため。
- 控除の額は保存しない。支払った額と条件を保存し、税マスタで計算する。
- 利用者識別番号は任意とする。[e-Tax データ](../output/etax-data.md)に入れるために使う。
- マイナンバーを入れる列は作らない。
  - 自由記述の欄に 12 桁の数字が入力されたときは、保存せずにエラーにする。

## 種類の例

- `deduction_item`：本人に関する控除（寡婦、ひとり親、障害者、勤労学生）は、金額の代わりに区分を持つ。
  - 勤労学生では、[勤労によらない所得の要件](../../../tax/income-tax/personal-deductions.md#所得要件)に合うことの確認も持つ。確認が無ければ保存しない。事業所得などが勤労によるものかを、入力から判断できないため。
- `other_income`：総合課税の配当は、配当控除の区分（株式、証券投資信託、対象外）を持つ。
- 寄附金は、確定申告書の[住民税に関する事項](../../../tax/local-taxes.md#確定申告書第二表の記入)に合わせて、寄附先の区分を持つ。
- 専従者の従事月数の条件は、`worked_months` で判定する。

## 決算から作る案

取り込んだ決算から、次の行の案を作る。利用者が確認して登録する。

- 譲渡所得：決算の[固定資産の売却](../../books/snapshot/tax-items.md#固定資産の売却)ごとに 1 行。登録した行に、元の資産の情報を持つ。
- 決算を取り込み直して元の売却が変わったら、差を示して確認を求める。登録した行を自動では書き換えない。

事業の源泉徴収税額と収入は登録しない。計算のときに、決算の[源泉徴収](../../books/snapshot/tax-items.md#源泉徴収された所得税)を読む。

- 未納付の額だけは、決算の後に入金があれば、利用者が `unpaid_withholding` で直せる。
  - `closing_partner_ref` は、決算の支払者の行を指す。`remaining_amount` は、直した後の未納付の額とし、決算の額を超えられない。
  - 決算を取り込み直したら、確認をやり直す。

## 前年からの写し

新しい年分を作るとき、申告情報のうち、次のものだけを写す。

- `taxpayer_profile`
- `business_profile`（特殊事情を除く）
- `family_member` の氏名、続柄、生年月日

金額は写さない。前年の額が残ったまま申告することを防ぐため。
