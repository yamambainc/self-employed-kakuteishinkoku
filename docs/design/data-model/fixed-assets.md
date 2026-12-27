# 固定資産

減価償却の対象になる資産と開業費、年分ごとの償却の結果を持つテーブルです。計算は[減価償却](../calculation/depreciation.md)に書きます。

## fixed_asset

| 列 | 内容 |
|---|---|
| `name`、`quantity` | 名前と数量 |
| `account_code` | 工具器具備品などの科目 |
| `acquired_on` | 取得日 |
| `service_started_on` | 事業に使い始めた日 |
| `acquisition_amount` | 取得価額 |
| `treatment` | 処理の方法。下の表 |
| `useful_life_years` | 耐用年数 |
| `useful_life_note` | 耐用年数を選んだ根拠。中古資産では計算の内訳 |
| `acquisition_entry_id` | 取得の仕訳 |
| `private_use_reduction_amount` | 家事用から転用した資産の、転用日までの減価の額 |
| `opening_year`、`opening_book_amount` | 帳簿の開始より前に取得した資産の、期首の未償却残高 |

| `treatment` | 処理 |
|---|---|
| `EXPENSE` | 使い始めた年の経費にする |
| `LUMP_SUM_3Y` | 一括償却資産として 3 年で償却する |
| `SMALL_ASSET_SPECIAL` | 少額減価償却資産の特例で、全額を経費にする |
| `STRAIGHT_LINE` | 定額法 |
| `DECLINING_BALANCE` | 定率法 |
| `DEFERRED_EQUAL` | 開業費を 60 か月で均等に償却する |
| `DEFERRED_OPTIONAL` | 開業費を、利用者が年分ごとに決めた額で償却する |

- 選べる処理は、取得日と取得価額で税マスタを引き、[少額の資産](../../tax/depreciation/small-assets.md)に従って絞る。
- `SMALL_ASSET_SPECIAL` は、取得した年分の `return_type` が青色のときだけ選べる。年間の限度額も検査する。
- 限度額や境界額と比べる取得価額は、年分の `tax_accounting` に合わせた税込または税抜の額とする。
- 開業費の扱いは[開業費](../../tax/business-income/expenses.md#開業費)に従う。取得日と使い始めた日には、開業日を入れる。
- 償却方法の既定は[償却方法](../../tax/depreciation/methods.md)に従う。
- `treatment` は、償却を計上した後は変えられない。

## fixed_asset_usage

事業で使う割合を、適用期間とともに持つ。列は `business_num`、`business_den`、`valid_from`、`valid_to` とする。

## fixed_asset_disposal

| 列 | 内容 |
|---|---|
| `disposed_on` | 除却または売却の日 |
| `kind` | `RETIRED`（除却）、`SOLD`（売却）、`PRIVATE_USE`（家事への転用） |
| `proceeds_amount` | 売却の額 |
| `journal_entry_id` | 帳簿から除く仕訳 |

- 除却損は、事業の経費にする。
- 売却の所得の区分は、`treatment` から[売却](../../tax/depreciation/use-and-disposal.md#売却)の表に従って決める。
  - 譲渡所得になる資産では、売却の額と未償却残高の差を、事業主借または事業主貸で記帳する。[申告情報](filing-inputs.md)に入れる譲渡の内容を示し、利用者が確認して登録する。
  - 事業所得になる資産では、売却の額を売上（雑収入）で記帳する。
- `LUMP_SUM_3Y` の資産は、除却や売却のあとも 3 年目まで償却を続ける。

## depreciation

1 つの資産の、1 つの年分の計算結果。(`asset_id`、`year`) を一意にする。

| 列 | 内容 |
|---|---|
| `opening_book_amount` | 期首の未償却残高 |
| `base_amount` | 償却の基礎になる金額 |
| `rate_num`、`rate_den`、`tax_rule_set_id` | 償却率と、その出所 |
| `months` | 償却期間の月数 |
| `depreciation_amount` | 償却費の全額 |
| `business_num`、`business_den` | 事業で使う割合 |
| `expense_amount` | 必要経費に入れる額 |
| `closing_book_amount` | 期末の未償却残高 |
| `journal_entry_id` | 決算の仕訳 |

- 決算の前は、計算結果を保存せずに画面へ返す。決算の仕訳を作るときに保存する。
- 青色と白色が変わっても、前の年分の `closing_book_amount` から続けて計算する。
