# 固定資産

減価償却の対象になる資産と開業費、年分ごとの償却の結果を持つテーブルです。計算は[減価償却](../calculation/depreciation.md)に書きます。

## fixed_asset

| 列 | 内容 |
|---|---|
| `name`、`quantity` | 名前と数量 |
| `account_code` | 工具器具備品などの科目 |
| `asset_class` | 資産の種類。建物、建物附属設備、構築物、機械装置、車両運搬具、工具器具備品、無形固定資産、繰延資産 |
| `acquired_on` | 取得日 |
| `service_started_on` | 事業に使い始めた日 |
| `acquisition_amount` | 取得価額 |
| `treatment` | 処理の方法。下の表 |
| `useful_life_years` | 耐用年数 |
| `useful_life_note` | 耐用年数を選んだ根拠。中古資産では計算の内訳 |
| `is_rental`、`is_short_lived` | 主要な業務でない貸付け用か、使用可能期間が 1 年未満か。[少額の資産](../../../tax/depreciation/small-assets.md#選べる方法)の判定に使う |
| `acquisition_entry_id` | 取得の仕訳 |
| `is_converted` | 家事用から転用した資産か |
| `private_use_reduction_amount` | 家事用から転用した資産の、転用日までの減価の額 |
| `opening_year`、`opening_book_amount` | 帳簿の開始より前に取得した資産の、期首の未償却残高 |
| `opening_revised_cost_amount` | 引き継いだ資産が、すでに改定償却率を使っているときの改定取得価額。使っていなければ空 |

| `treatment` | 処理 |
|---|---|
| `EXPENSE` | 使い始めた年の経費にする |
| `LUMP_SUM_3Y` | 一括償却資産として 3 年で償却する |
| `SMALL_ASSET_SPECIAL` | 少額減価償却資産の特例で、全額を経費にする |
| `STRAIGHT_LINE` | 定額法 |
| `DECLINING_BALANCE` | 定率法 |
| `DEFERRED_EQUAL` | 開業費を 60 か月で均等に償却する |
| `DEFERRED_OPTIONAL` | 開業費を、利用者が年分ごとに決めた額で償却する |

- 選べる処理は、取得日と取得価額で税マスタを引き、[少額の資産](../../../tax/depreciation/small-assets.md)に従って絞る。
- `SMALL_ASSET_SPECIAL` は、使い始めた年分の `return_type` が青色のときだけ選べる。[年間の限度額](../calculation/depreciation.md#少額の資産の判定)も検査する。
- 限度額や境界額と比べる取得価額は、年分の `tax_accounting` に合わせた税込または税抜の額とする。
- 開業費の扱いは[開業費](../../../tax/business-income/expenses.md#開業費)に従う。取得日と使い始めた日には、開業日を入れる。
- 選べる償却方法と既定は、`asset_class` と取得日から[償却方法](../../../tax/depreciation/methods.md)に従って決める。償却の終わりの残高も `asset_class` で決める。
- `asset_class` は `account_code` から推測しない。科目は利用者が追加できるため。
- 取得の仕訳では、資産の科目を、事業の分と家事の分の 2 行に分ける。家事の分は不課税とする。根拠は[事業と家事の両方に使う支出](../../../tax/consumption-tax/purchase-credit.md#事業と家事の両方に使う支出)に従う。
- 転用した資産では、登録のときに減価の額を計算し、転用日の未償却残高を事業主借から入れる仕訳を作る。
- 取得の仕訳の資産の額より多く、台帳に登録できない。台帳に無い取得は、固定資産の画面に示す。
- 計算に使う値は、締めた年分で償却を計上した後と、除却や売却をした後は変えられない。締めていない年分では、変えると償却の仕訳の作り直しを求める。
- 使い始めた年以後に締めた年分がある資産は、登録できない。締めた年分の償却費が変わるため。先に締めを解除する。
- 誤って登録した資産は取り消せる。締めていない年分の償却を打ち消す。

## fixed_asset_usage

事業で使う割合を、適用期間とともに持つ。列は `business_num`、`business_den`、`valid_from`、`valid_to` とする。

開業費では、任意償却の年分ごとの額を `fixed_asset_optional_amount` に持つ。

## fixed_asset_disposal

| 列 | 内容 |
|---|---|
| `disposed_on` | 除却または売却の日 |
| `kind` | `RETIRED`（除却）、`SOLD`（売却）、`PRIVATE_USE`（家事への転用） |
| `proceeds_amount` | 売却の額。除却では廃材を売った額、家事への転用ではその時の時価 |
| `insurance_amount` | 除却で受け取った保険金 |
| `expense_amount` | 譲渡にかかった費用 |
| `voided_at` | 取り消した日時 |

- 帳簿価額、売却の額、譲渡費用を、別の仕訳にする。口座の入出金と、1 件ずつ対応させるため。仕訳は `fixed_asset_disposal_entry` で結び付ける。
- 開業費では使わない。廃業した日は、[年分](fiscal-year.md#fiscal_year)から取る。
- 額は、どれも家事の分を含む資産全体の額とする。
- 家事への転用では、[時価](../../../tax/consumption-tax/taxable-status.md)を課税売上げにするため、事業主貸と事業主借の仕訳を足す。課税事業者の年分では、時価の入力を必須とする。
- 廃材を売った額の事業の分には、課税売上の税区分を付ける。保険金には付けない。
- 除却損は、事業で使う割合の分だけを経費にする。残りは事業主貸とする。
- 売却の所得の区分は、`treatment` から[売却](../../../tax/depreciation/use-and-disposal.md#売却)の表に従って決める。
  - 譲渡所得になる資産では、次の 2 組の行で記帳する。差額だけの行にしない。売却の額を、消費税の売上として集計するため。
    - 預金など / 事業主借：売却の額。事業主借の行に、課税売上の税区分と、[固定資産の売却の事業区分](../../../tax/consumption-tax/simplified.md#みなし仕入率)を既定で付ける
    - 事業主貸 / 資産の科目：未償却残高
  - 譲渡所得になる資産の売却は、所得の計算をせずに、[決算の結果](../snapshot/tax-items.md#固定資産の売却)に含める。
  - 譲渡所得になる資産の譲渡費用は、事業主貸で記帳する。事業の経費にすると、譲渡所得の計算と二重に引くため。行には、課税仕入の税区分を付けられる。
  - 事業所得になる資産では、売却の額を売上（雑収入）、費用を経費で記帳する。
- 事業と家事の両方に使った資産では、売却の額の行も事業の分と家事の分に分け、家事の分は不課税とする。
- 取り消すと、償却と除却の反対仕訳を作り、資産を使用中に戻す。

## depreciation

1 つの資産の、1 つの年分の計算結果。(`asset_id`、`year`) を一意にする。

| 列 | 内容 |
|---|---|
| `opening_book_amount` | 期首の未償却残高 |
| `base_amount` | 償却の基礎になる金額 |
| `rate_num`、`rate_den`、`tax_rule_set_id` | 償却率と、その出所 |
| `revised_cost_amount` | 改定償却率を使った年分の、改定取得価額。使っていなければ空 |
| `months` | 償却期間の月数 |
| `depreciation_amount` | 償却費の全額 |
| `business_num`、`business_den` | 事業で使う割合 |
| `expense_amount` | 必要経費に入れる額 |
| `closing_book_amount` | 期末の未償却残高 |
| `journal_entry_id` | 決算の仕訳 |

- 償却の額が 0 円の年分も保存する。後の年分が、前の年分の結果から計算するため。
- 決算の前は、計算結果を保存せずに画面へ返す。決算の仕訳を作るときに保存する。
