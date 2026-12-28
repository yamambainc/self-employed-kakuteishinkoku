# 勘定科目と取引先

仕訳行が参照する、科目、税区分、取引先のテーブルです。

## account

| 列 | 内容 |
|---|---|
| `code` | 科目の名前。主キー。登録後は変えない |
| `name` | 画面と帳簿に出す名前 |
| `category` | `ASSET`、`LIABILITY`、`EQUITY`、`REVENUE`、`EXPENSE` |
| `report_line` | 決算書の行。[`report_line` の一覧](../snapshot/statement-items.md#report_line)から選ぶ |
| `default_tax_category` | 既定の税区分。内容によって変わる科目では空 |
| `system_role` | 処理が参照する役割。無ければ空 |
| `is_active` | 新しい仕訳で選べるか |

- 決算書に印刷されている科目は、初期データとして登録する。
- 決算書に印刷されていない科目のうち、使う人の多い会議費、新聞図書費、支払手数料と、固定資産除却損も登録する。決算書では追加用の行に載せる。
- 科目を選ぶ画面では、よく使う科目を先に出し、短い例を添える。例は初期データの科目だけに付け、データベースには持たない。
- 地代家賃には、既定の税区分を置かない。住宅は非課税、事務所は課税で、決めつけると控除を誤るため。
- `code`、`category`、`system_role` は変えない。過去の帳簿の意味が変わるため。
- 利用者は経費などの科目を追加できる。`report_line` の指定を必須とする。
  - 決算書のどの行にも載らない科目があると、決算書と帳簿の合計が合わなくなるため。
- 追加用の行に入る科目の数を超えるときは、追加した科目の `report_line` を雑費にまとめるよう求める。

`system_role` には、自動で作る仕訳が使う科目を割り当てる。

| 役割 | 用途 |
|---|---|
| `RECEIVABLE` | 売掛金 |
| `OWNER_DRAW`、`OWNER_CONTRIBUTION` | 事業主貸、事業主借 |
| `CAPITAL` | 元入金 |
| `OWNER_DRAW_WITHHOLDING` | 源泉徴収された所得税。決算書では事業主貸に合算する |
| `TRANSFER_CLEARING` | 資金移動中。日付がずれる口座間の移動 |
| `DEPRECIATION` | 減価償却費 |
| `INPUT_TAX`、`OUTPUT_TAX`、`TAX_PAYABLE` | 仮払消費税、仮受消費税、未払消費税 |
| `INTERIM_TAX_ASSET` | 税抜経理の中間納付。仮払金に合算する |
| `INTERIM_TAX_EXPENSE` | 税込経理の中間納付。租税公課に合算する |

## tax_category

消費税の税区分。率は持たず、仕訳行の `tax_date` で税マスタから引く。

| 列 | 内容 |
|---|---|
| `code` | 主キー |
| `side` | `SALE`（売上）、`SALE_RETURN`（売上の返品と値引き）、`PURCHASE`（仕入）、`PURCHASE_RETURN`（仕入の返品と値引き）、`BAD_DEBT`（貸倒れ）、`BAD_DEBT_RECOVERY`（貸倒れの回収） |
| `treatment` | 課税、輸出免税、非課税、不課税 |
| `rate_kind` | `STANDARD`（標準）、`REDUCED_FOOD`（軽減、飲食料品）、`REDUCED_NEWSPAPER`（軽減、新聞）。課税でなければ空 |

- 飲食料品と新聞を分けるのは、同じ期間に税率が違うことがあるため。

## partner

| 列 | 内容 |
|---|---|
| `name`、`name_kana` | 名前と読み |
| `address` | 住所。決算書の売上先と支払先の欄に使う |
| `corporate_number` | 法人番号 |
| `default_account_code` | [既定の科目](#既定の科目) |

- `partner_alias` に、明細に現れる名前を複数持つ。照合には[正規化した名前](source-lines.md#名前の正規化)を使う。
- `partner_invoice_registration` に、適格請求書発行事業者の登録番号と適用期間を持つ。
  - 登録と取消の日によって、同じ取引先でも仕入税額控除の扱いが変わるため。
  - 期間の重なりは、税マスタと同じ方法で拒否する。

### 既定の科目

取引先を決めると科目も決まる取引で、科目を選ぶ手間を省く。次の所で使う。

- 仕訳の[候補](../flows/posting.md#候補の作り方)
- 仕訳の入力で取引先を選んだときの、空の科目
- まとめた仕訳の、科目の[初めの値](../flows/bulk-posting.md#初めの値)

次の決まりに従う。

- 科目がすでに入っている行は変えない。
- 借方に収益の科目、貸方に経費の科目は入れない。返品や値引きの仕訳になるため。
- 使わない設定の取引先と科目では使わない。
- 明細の口座と同じ科目は使わない。
- カードの返金では使わない。
- [自動の確定](../flows/posting.md#自動の確定)には使わない。

## apportionment_rule

事業と家事の両方に使う支出の、按分の割合。

| 列 | 内容 |
|---|---|
| `account_code`、`partner_id` | 対象。取引先は空でもよい |
| `business_num`、`business_den` | 事業で使う割合 |
| `timing` | `ENTRY`（仕訳のとき）、`YEAR_END`（決算のとき） |
| `basis_note` | 割合の根拠 |
| `valid_from`、`valid_to` | 適用期間 |

- 取引先を指定した割合を優先する。
- 締めた年分にかかる割合は変えられない。終わりの日を入れて、新しい割合を足す。
- `timing` は 1 つだけ選ぶ。両方で按分して経費を減らしすぎることを防ぐため。
- 計算は[家事按分](../calculation/apportionment.md)に従う。
