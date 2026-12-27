# 税制

日本の個人事業主が、所得税と消費税の確定申告をするために必要な税の決まりをまとめる。
控除額・税率・期限などの値と、計算と帳票の根拠は、ここを正本とする。

## 対象

- 居住者である個人事業主の、令和7年分（2025年）以後の申告を対象とする。
- 事業以外の所得は、総合課税の所得と、株式・先物取引の分離課税を対象とする。
- 土地建物の譲渡、山林所得、退職所得、非居住者の課税は対象としない。

## 適用期間の表し方

値には、適用を始める日と終える日を付ける。どの日付で判定するかは、値の種類で異なる。

| 判定に使う日付 | 使う値の例 |
|---|---|
| 年分（その年の1月1日〜12月31日） | 所得控除、所得税率、青色申告特別控除 |
| 取得日 | 少額減価償却資産の上限額、償却方法、償却率 |
| 供用日 | 償却を始める月、少額減価償却資産を必要経費にする年 |
| 取引日（資産の譲渡等・課税仕入れの日） | 消費税率、免税事業者等からの仕入れの控除割合 |
| 支払日 | 源泉徴収の税率 |
| 契約日 | 生命保険料控除の新旧の区分 |

- 期間は、初日と末日を含む。
- 適用期間を書いていない値は、令和7年分以前から期限の定めなしとする。
- 「令和7年分以前から」と書いた値は、令和7年分より前に始まっている。
- 「期限の定めなし」と書いた値は、終わりの日が法令に無い。

## 一覧

「申告の流れ」と[青色申告特別控除](blue-return/special-deduction.md)を先に読み、あとは必要なページを読む。

### 申告の流れ

- [申告の全体像](filing/overview.md)：流れ、提出書類、期限、届出
- [申告書の提出方法](filing/submission.md)：提出方法の違い、e-Tax のデータの仕様と送信

### 青色申告と白色申告

- [青色申告特別控除](blue-return/special-deduction.md)
- [青色申告の帳簿と保存](blue-return/books.md)
- [電子帳簿と電子取引データの保存](blue-return/electronic-books.md)
- [白色申告](white-return/rules.md)
- [青色申告と白色申告の切替](white-return/switching.md)

### 事業所得

- [収入と費用の計上時期と決算整理](business-income/recognition.md)：貸倒れも含む
- [必要経費と事業主の勘定](business-income/expenses.md)：家事按分、専従者、開業費も含む

### 減価償却

- [減価償却の計算方法](depreciation/methods.md)
- [少額の減価償却資産](depreciation/small-assets.md)
- [按分・転用・除却・売却](depreciation/use-and-disposal.md)
- [償却率表](depreciation/rates.md)
- [旧定額法の償却率表](depreciation/old-straight-line-rates.md)：家事用からの転用に使う
- [耐用年数](depreciation/useful-lives.md)

### 所得税

- [所得税の計算の流れ](income-tax/calculation.md)：税率、復興特別所得税、防衛特別所得税、予定納税
- [報酬の源泉徴収](income-tax/withholding.md)
- [損益通算と純損失の繰越し](income-tax/losses.md)
- [基礎控除](income-tax/basic-deduction.md)
- [配偶者・扶養親族などの控除](income-tax/personal-deductions.md)
- [保険料・医療費・寄附金などの控除](income-tax/insurance-and-other-deductions.md)

### 事業以外の所得

- [総合課税の所得](other-income/aggregate.md)
- [分離課税の所得](other-income/separate.md)

### 消費税

- [消費税の納税義務](consumption-tax/taxable-status.md)
- [消費税の税率](consumption-tax/rates.md)
- [消費税の納付税額の計算](consumption-tax/calculation.md)：2割特例、3割特例も含む
- [仕入税額控除](consumption-tax/purchase-credit.md)
- [簡易課税](consumption-tax/simplified.md)
- [消費税の届出](consumption-tax/elections.md)
- [消費税の経理方式](consumption-tax/accounting.md)

### 帳票

- [所得税青色申告決算書（一般用）](forms/blue-return-statement.md)
- [収支内訳書（一般用）](forms/income-statement.md)
- [確定申告書](forms/final-return.md)
- [消費税及び地方消費税の確定申告書](forms/consumption-tax-return.md)

### 地方の税

- [住民税・個人事業税](local-taxes.md)
