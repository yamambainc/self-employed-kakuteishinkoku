# 年分と設定

申告の状態と、申告だけで決まる設定を年分ごとに持つテーブルです。

## filing_year

| 列 | 内容 |
|---|---|
| `year` | 西暦の年。主キー |
| `state` | `OPEN` または `FINALIZED` |
| `active_import_id` | 計算に使う[取り込んだ決算](closing-import.md)。無ければ空 |

`filing_year_event` に、確定と確定の解除を残す。

- 列は、種類、理由、日時、操作した主体、使った決算の `closing_import_id`、固定した `calculation_run_id` とする。

## filing_year_setting

| 列 | 値 |
|---|---|
| `extended_due_on` | 災害などで所得税の申告期限が延長された人の、延長後の期限。通常は空 |
| `electronic_books` | `NONE`、`SUPERIOR`（優良な電子帳簿）、`SEAMLESS`（デジタルシームレス保存） |

- `electronic_books` を申告の設定とするのは、控除の額と申告書の記帳の区分だけに使うため。
- `electronic_books` の既定は `NONE` とする。[優良な電子帳簿](../../../tax/blue-return/electronic-books.md)の条件には、このツールの外の備付けと届出が含まれるため。
- 青色と白色、消費税の扱い、経理方式は持たない。取り込んだ決算の値を使う。
- `FINALIZED` の年分の設定の変更は、トリガーで拒否する。

`filing_year_income_kind` に、その年にある事業以外の所得の種類を 1 行ずつ持つ。
選ばれていない種類の[申告情報](filing-inputs.md)は登録できない。

## 新しい年分の作成

- 直前の年分の設定と所得の種類を写して作る。`extended_due_on` は写さない。写した直後は、画面で確認を求める。
- 決算サービスに同じ年分が無くても作れる。申告情報の入力を先に進められるようにするため。

## filing_year_confirmation

設定の写しの確認と、利用者だけが判断できる条件への答えを持つ。

- 列は `year`、`code`（確認の種類）、`answer`、`confirmed_at`、`actor`、`invalidated_at` とする。
- 次の `code` は、`answer` を `NONE`（なし）、`EXISTS`（あり）とする。
  - `UNSUPPORTED_INCOME`：[対応しない所得](../../../requirements/README.md#対応しないこと)
  - `UNSUPPORTED_TAX_CREDIT`：配当控除を除く税額控除と、外貨建ての証券投資信託の[配当控除](../../../tax/other-income/aggregate.md#配当控除)
  - `UNSUPPORTED_DEDUCTION`：国外に住む親族についての控除
  - `UNSUPPORTED_LOSS`：特定非常災害による繰越期間の延長と、純損失の繰戻しによる還付の請求
- `UNSUPPORTED_LOSS` は、翌年に繰り越せる損失が生じた年分と、[繰越損失](loss-carryovers.md)の登録がある年分だけで確認する。期限が切れた損失の登録も含む。
  - どちらも繰越額を変えるもので、損失の無い年分には関係しないため。
- `UNSUPPORTED_DEDUCTION` は、[親族](filing-inputs.md)の登録がある年分だけで確認する。
- `electronic_books` が `NONE` でないときは、次のことを確認する。
  - 年の最初の記録から、要件を満たして保存していること
  - 届出書を出したこと、または期限までに出すこと
- 前の年分の答えを写さない。年ごとに事情が変わるため。
- 確認の対象にした設定や、取り込んだ決算の青色と白色が変わったら、`invalidated_at` を入れて、もう一度確認を求める。

### 送信の確認

e-Tax で申告を送信したかどうかを、所得税は `INCOME_TAX_SENT`、消費税は `CONSUMPTION_TAX_SENT` として確認する。

- `answer` は `NOT_SENT`（送信していない）、`ON_TIME`（期限内に送信した）、`LATE`（期限の後に送信した）とする。転記の一覧を使って送信した場合も含む。
- 未回答でも申告を確定できる。確定した後でも答えられ、直せる。送信は確定の後にするため。
- 設定や決算が変わっても、`invalidated_at` を入れない。送信した事実は変わらないため。
- 答えで変わることは、[青色申告特別控除](../calculation/income-tax.md#青色申告特別控除)と[期限の後の出力](../output/README.md#申告期限を過ぎたとき)に書く。
