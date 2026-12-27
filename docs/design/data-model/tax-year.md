# 年分と設定

申告の種類や消費税の扱いを年分ごとに持つテーブルです。
仕訳の入力、計算、書類の選択は、すべてこの設定を見て決めます。

## tax_year

| 列 | 内容 |
|---|---|
| `year` | 西暦の年。主キー |
| `state` | `OPEN` または `CLOSED` |
| `book_start_date` | 帳簿の開始日。通常は 1 月 1 日、開業した年は開業日 |

- `CLOSED` の年分への仕訳の追加は、トリガーで拒否する。
- 締めと締めの解除は `tax_year_event` に、種類、理由、日時、操作した主体を残す。

## tax_year_setting

年分ごとに 1 行を持つ。

| 列 | 値 |
|---|---|
| `return_type` | `BLUE`（青色）、`WHITE`（白色） |
| `submission_method` | `ETAX`、`PAPER` |
| `electronic_books` | `NONE`、`SUPERIOR`（優良な電子帳簿）、`SEAMLESS`（デジタルシームレス保存） |
| `consumption_tax_method` | `EXEMPT`（免税）、`SPECIAL`（特例）、`SIMPLIFIED`（簡易）、`STANDARD`（本則） |
| `consumption_tax_special_code` | 特例の種類。税マスタにある特例から選ぶ |
| `taxable_from` | その年の課税期間の開始日。年の途中の登録では登録日 |
| `simplified_category` | 簡易課税の既定の事業区分 |
| `tax_accounting` | `INCLUDED`（税込）、`EXCLUDED`（税抜） |
| `invoice_registration_no` | 適格請求書発行事業者の登録番号 |
| `invoice_registered_on` | 登録日 |

- 免税の年は `tax_accounting` を `INCLUDED` に限る。
- 課税の年は `taxable_from` を必須とする。
- `CLOSED` の年分の設定の変更は、トリガーで拒否する。

`tax_year_income_kind` に、その年にある事業以外の所得の種類を 1 行ずつ持つ。
選ばれていない種類の[申告情報](filing-inputs.md)は登録できない。

## 新しい年分の作成

- 直前の年分の設定と所得の種類を写して作る。
- 写した直後は、画面で確認を求める。確認するまで締められない。

## 設定の検査

設定が税制の要件に合わないときは、該当する決まりへのリンクと理由を示す。

- 青色申告特別控除の額は設定に持たず、条件から[計算](../calculation/income-tax.md)する。
- 特例と簡易課税は、選んだ年に適用期間があるかを税マスタで確認する。
- `electronic_books` の既定は `NONE` とする。[優良な電子帳簿](../../tax/blue-return/electronic-books.md)の条件には、このツールの外の備付けと届出が含まれるため。
- 税務署への届出や承認の有無は判定できない。利用者に確認を求める項目として示す。

## 設定で変わるもの

| 対象 | 見る列 |
|---|---|
| 選べる減価償却の処理 | `return_type` |
| 仮受消費税と仮払消費税の行を作るか | `tax_accounting` |
| 納付する消費税の計算 | `consumption_tax_method`、`taxable_from` |
| 出力する書類 | `return_type`、`consumption_tax_method`、`tax_year_income_kind` |

- 設定を変えても、登録済みの仕訳は書き換えない。
- 新しい設定と合わない仕訳は、締めの前の検査で一覧に出す。利用者が訂正する。

## 年をまたぐ引き継ぎ

- 期首残高、固定資産の未償却残高、売掛金の残りは、`return_type` に関係なく引き継ぐ。
- 期首残高は、前の年分の仕訳から計算する。保存しない。
  - 前の年分の締めを解除して直したときに、次の年分の期首も自動で一致させるため。
- 最初の年分だけは、利用者が入力した期首残高を開始仕訳として登録する。
- 引き継ぎの計算は[貸借対照表と損益計算書](../calculation/financial-statements.md#翌年への繰越)に従う。
