# 年分と設定

決算の種類や消費税の扱いを年分ごとに持つテーブルです。

## fiscal_year

| 列 | 内容 |
|---|---|
| `year` | 西暦の年。主キー |
| `state` | `OPEN` または `CLOSED` |
| `book_start_date` | 帳簿の開始日。開業した年は開業日、ほかの年は 1 月 1 日に限る |
| `is_opening_year`、`closed_business_on` | 開業した年か、廃業した年の廃業日 |

- 締めと締めの解除は `fiscal_year_event` に、種類、理由、日時、操作した主体を残す。

## fiscal_year_setting

年分ごとに 1 行を持つ。

| 列 | 値 |
|---|---|
| `return_type` | `BLUE`（青色）、`WHITE`（白色） |
| `consumption_tax_method` | `EXEMPT`（免税）、`SIMPLIFIED`（簡易）、`STANDARD`（本則） |
| `consumption_tax_special_code` | 2 割特例などの特例。使わなければ空。税マスタにある特例から選ぶ |
| `taxable_from` | その年に課税事業者になった日。前の年から続いていれば 1 月 1 日、年の途中の登録では登録日。計算の対象の始まりに使う |
| `base_period_sales_amount`、`specified_period_sales_amount` | 納税義務の判定に使う過去の課税売上高。帳簿だけでは分からない年に入力する。その人のすべての事業の合計とする |
| `specified_period_salary_amount` | 特定期間に払った給与。課税売上高の代わりに判定に使える |
| `has_taxable_election` | 課税事業者選択届出書の効力がある |
| `is_exemption_restricted` | 高額な資産の購入などで、[免税事業者になれない](../../../tax/consumption-tax/taxable-status.md)年 |
| `interim_national_amount`、`interim_local_amount` | 消費税の中間納付の、国税と地方消費税の額 |
| `simplified_category` | 簡易課税の既定の事業区分 |
| `tax_accounting` | `INCLUDED`（税込）、`EXCLUDED`（税抜） |
| `tax_accrued_in` | 納付額を計上する年。`THIS_YEAR`（税額を計算した年）、`NEXT_YEAR`（納付した年） |
| `invoice_registration_no` | 適格請求書発行事業者の登録番号 |
| `invoice_registered_on` | 登録日 |

- 免税の年は `tax_accounting` を `INCLUDED` に限り、`has_taxable_election` と `is_exemption_restricted` を認めない。
- 税抜経理では `tax_accrued_in` を `THIS_YEAR` に限る。
- 課税の年は `taxable_from` を必須とする。
- 特例は、簡易と本則のどちらとも組み合わせられる。使う申告書の様式が、届出の状態で変わるため。
- `CLOSED` の年分の設定の変更は、トリガーで拒否する。

## 新しい年分の作成

- 直前の年分の設定を写して作る。中間納付の額、過去の課税売上高と給与、`is_exemption_restricted`、次の年分に使えない特例は写さない。
- 写した直後は、画面で確認を求める。

## fiscal_year_confirmation

設定の写しの確認と、利用者だけが判断できる条件への答えを持つ。

- 列は `year`、`code`（確認の種類）、`answer`、`confirmed_at`、`actor`、`invalidated_at` とする。

| `code` | 確認すること | 確認する年分 |
|---|---|---|
| `COPIED_SETTINGS` | 前の年分から写した設定 | 写して作った年分 |
| `PRIOR_TAXABLE_PERIOD` | 帳簿の開始より前に課税事業者だった期間 | 最初の年分 |
| `OTHER_TAXABLE_SALES` | 帳簿に無い課税売上げ（事務所や駐車場の賃貸など）の有無 | すべての年分 |
| `BLUE_RETURN_APPROVAL` | 青色申告の承認を受けていること | `return_type` が `BLUE` の年分 |
| `CONSUMPTION_TAX_NOTICE` | 消費税の設定が、課税事業者や簡易課税の選択の[届出](../../../tax/consumption-tax/elections.md)の効力、適格請求書発行事業者の登録と合うこと | すべての年分 |

- 未回答のときや、答えと設定が合わないときに締められるかは、[締めの前の検査](../flows/closing.md#締めの前の検査)に従う。
- `OTHER_TAXABLE_SALES` のほかの `answer` は `YES`（はい）、`NO`（いいえ）とする。
- `CONSUMPTION_TAX_NOTICE` を免税の年分でも確認するのは、届出や登録が有効なら、課税売上高が少なくても[課税事業者になる](../../../tax/consumption-tax/taxable-status.md)ため。
- `OTHER_TAXABLE_SALES` の `answer` は `NONE`（なし）、`EXISTS`（あり）とする。
  - 消費税は、[その人のすべての課税売上げ](../../../tax/consumption-tax/taxable-status.md#課税売上高)を合わせて計算するため。
  - 前の年分の答えを写さない。年ごとに事情が変わるため。
  - 「あり」の扱いは[消費税の計算を止める条件](../calculation/consumption-tax.md#計算を止める条件)に従う。
  - 課税事業者の年分では、答えるまで消費税を計算しない。
- 確認の対象にした設定を変えたら、`invalidated_at` を入れて未回答に戻し、もう一度確認を求める。

## 設定の検査

設定が税制の要件に合わないときは、該当する決まりへのリンクと理由を示す。

- 特例と簡易課税は、選んだ年に適用期間があるかを税マスタで確認する。
- 免税を選べるか、簡易と特例の条件に合うかは、過去の課税売上高から[納税義務](../../../tax/consumption-tax/taxable-status.md)に従って示す。
  - 過去の課税売上高が空なら、帳簿から求める。その期間の全体の帳簿があり、未仕訳の取引が無く、その年分の `OTHER_TAXABLE_SALES` が「なし」のときに限る。
- 青色申告の承認と、消費税の届出と登録は、利用者に[確認](#fiscal_year_confirmation)を求める。

## inventory_adjustment

[棚卸資産の調整](../../../tax/consumption-tax/elections.md#免税と課税が切り替わるときの棚卸資産)の対象の在庫を、1 行に 1 つ持つ。

| 列 | 内容 |
|---|---|
| `year` | 調整する年分 |
| `kind` | `OPENING`（課税事業者になった日の前日の在庫）、`CLOSING`（翌年に免税になる年の年末の在庫） |
| `description`、`cost_amount` | 在庫の名前と、税込の取得費用 |
| `rate_kind`、`purchased_on` | 税率の種類と、仕入れた日 |
| `is_transitional` | インボイスの無い仕入れか |

- 特例を使わない本則課税の年分だけで登録できる。

## 設定で変わるもの

| 対象 | 見る列 |
|---|---|
| 選べる減価償却の処理 | `return_type` |
| 仮受消費税と仮払消費税の行を作るか | `tax_accounting` |
| 納付する消費税の計算 | `consumption_tax_method`、`consumption_tax_special_code`、`taxable_from` |
| 損益計算書の行の並び | `return_type` |

- 設定を変えても、登録済みの仕訳は書き換えない。
- 新しい設定と合わない仕訳は、締めの前の検査で一覧に出す。利用者が訂正する。

## 年をまたぐ引き継ぎ

- 期首残高、固定資産の未償却残高、売掛金の残りは、`return_type` に関係なく引き継ぐ。
- 期首残高は、前の年分の仕訳から[計算](../calculation/financial-statements.md#翌年への繰越)する。保存しない。
  - 前の年分の締めを解除して直したときに、次の年分の期首も自動で一致させるため。

## 最初の年分

- 前の年から事業をしている場合は、前年の貸借対照表の期末残高を、期首残高として入力する。
- 年の途中に開業した場合は、開業のときの残高を入力する。残高が無ければ省ける。
- 入力した残高から、`book_start_date` を取引日とする開始仕訳を作る。
- 元入金は入力せず、資産から負債を引いた額とする。
  - 前年の貸借対照表の事業主貸、事業主借、所得は、期首の元入金に含まれるため。
- 固定資産と売掛金は、台帳の期首の合計と、入力した残高が一致することを検査する。
- 開始仕訳は、年分を締めるまで入力し直せる。反対仕訳と新しい仕訳で置き換える。
