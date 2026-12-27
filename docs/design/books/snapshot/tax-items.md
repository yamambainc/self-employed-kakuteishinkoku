# 税の項目

[決算スナップショット](README.md)のうち、所得税と消費税の申告に使う項目です。

## 源泉徴収された所得税

`withholdings` に、支払者ごとの行を持つ。集計の決まりは[売掛金](../data-model/receivables.md#源泉徴収税額の集計)に書く。

| 項目 | 内容 |
|---|---|
| `partner_ref` | 取引先の ID。版が変わっても同じ取引先を指す |
| `partner` | 名前、所在地、登録番号、法人番号 |
| `revenue_amount` | 源泉徴収の対象の収入 |
| `withheld_amount` | 源泉徴収税額 |
| `unreceived_amount` | そのうち、作った時点で入金していない報酬に対応する額 |

## 固定資産の売却

`asset_disposals` に、譲渡所得になる資産の売却を 1 件ずつ持つ。

- 資産の名前と種類
- 取得日、使い始めた日、売却日
- 取得価額、売却した時の未償却残高
- 売却の額、譲渡費用。資産全体の額とする
- 事業で使う割合

## 消費税

`consumption_tax` に、消費税の申告書と付表の全欄の値を持つ。欄の一覧は[消費税の申告書](../../../tax/forms/consumption-tax-return.md)に従う。

| 項目 | 内容 |
|---|---|
| `status` | 計算の状態。下の表 |
| `form` | 使う申告書。`GENERAL`（一般用）、`SIMPLIFIED`（簡易課税用） |
| `special_code` | 適用した特例 |
| `annual_amount`、`balance_amount` | 中間納付を引く前の年税額と、引いた後の納付額。国税と地方消費税の合計で、還付は負 |
| `values` | 第一表、第二表、付表の欄ごとの値。帳票の ID とページ（`SHA010-1` など）ごとに、項目コードと値を持つ |
| `base_period_sales_amount` | 基準期間の課税売上高 |
| `interim_national_amount`、`interim_local_amount` | 中間納付の額 |

| `status` | 意味 |
|---|---|
| `EXEMPT` | 免税の年分。値を持たない |
| `CALCULATED` | 計算した値を持つ |
| `NOT_CALCULATED` | 計算を止めた。理由を `reason` に入れ、値を持たない |

- 計算を止める条件は[消費税](../calculation/consumption-tax.md#計算を止める条件)に従う。
- 様式の欄が定まっていない年分では、`CALCULATED` でも `values` を空にする。
- 割賦基準、延払基準、工事進行基準、現金主義、積上げ計算の欄は、すべて「無」とする。どれにも対応しないため。
- 控除税額の計算方法は、本則課税では「全額控除」とする。ほかの方法では計算を止めるため。
- `EXEMPT` でも、納税義務を判定できていないときと、課税事業者になる条件に当たるときは、`liability_checked` を偽とし、理由を `reason` に入れる。

## 事業の税に関する事項

- 開業と廃業の区分は、`period` から求められる。
- 事業用資産の譲渡損失の有無は、`asset_disposals` から求められる。
