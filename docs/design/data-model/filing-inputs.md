# 申告情報

帳簿に現れない情報を、年分ごとに登録するテーブルです。確定申告書と消費税の申告書の計算に使います。

| テーブル | 内容 | 主な列 |
|---|---|---|
| `taxpayer_profile` | 氏名、住所、納税地、生年月日、職業、屋号、電話番号、提出先の税務署、還付金の受取口座、利用者識別番号、住民税と事業税に関する事項 | 年分ごとに 1 行 |
| `other_income` | 事業以外の所得 | `kind`、`payer_name`、`revenue_amount`、`expense_amount`、`withheld_amount`、`detail_json` |
| `deduction_item` | 保険料、寄附金、医療費などの控除 | `kind`、`payee_name`、`paid_amount`、`detail_json` |
| `family_member` | 配偶者、扶養親族、事業専従者 | `relation`、`birth_date`、`income_amount`、`disability`、`lives_together`、`role`、専従者の `worked_months`、`salary_amount`、`bonus_amount`、`withheld_amount` |
| `statement_detail` | 決算書と収支内訳書の内訳欄のうち、仕訳から作れないもの | `kind`、`partner_id`、`amount`、`expense_amount`、`detail_json` |
| `tax_prepayment` | 予定納税と、消費税の中間納付 | `tax_kind`、`amount` |

- 前年までの損失は[繰越損失](loss-carryovers.md)に登録する。
- 予定納税の `amount` には、納めた額ではなく、通知された額を入れる。

## 決まり

- どの行も `year` を持ち、`tax_year` を参照する。`CLOSED` の年分への変更はトリガーで拒否する。
- `kind` ごとに要る項目は、`detail_json` の型として app で定義し、保存の前に検査する。
  - 控除の種類ごとの項目は改正で変わり、列にすると過去の年分の形も変わるため。
- 控除の額は保存しない。支払った額と条件を保存し、税マスタで計算する。
- 利用者識別番号は任意とする。[e-Tax データ](../output/etax-data.md)に入れるために使う。
- マイナンバーを入れる列は作らない。
  - 自由記述の欄に 12 桁の数字が入力されたときは、保存せずにエラーにする。
- 控除証明書などのファイルは[証憑](documents.md)に登録し、申告情報の行に結び付ける。

## 種類の例

- `deduction_item`：本人に関する控除（寡婦、ひとり親、障害者、勤労学生）は、金額の代わりに区分を持つ。
- 寄附金は、確定申告書の[住民税に関する事項](../../tax/local-taxes.md#確定申告書第二表の記入)に合わせて、寄附先の区分を持つ。
- `statement_detail`：次の種類を持つ。
  - 地代家賃：賃借物件、権利金、更新料、賃借料の別
  - 給料賃金：氏名、年齢、従事月数、給料、賞与、源泉徴収税額
  - 本年中における特殊事情：文章
- 地代家賃と給料賃金の内訳の合計は、その科目の残高と比べる。違えば書類を出力しない。
- 専従者控除の従事月数の条件は、`worked_months` で判定する。

## 前年からの写し

新しい年分を作るとき、次のものだけを写す。

- `taxpayer_profile`
- `family_member` の氏名、続柄、生年月日

金額は写さない。前年の額が残ったまま申告することを防ぐため。
