# 仕訳

複式簿記の仕訳と、その訂正の履歴を持つテーブルです。帳簿と決算書は、すべてこのテーブルから集計します。

## journal_entry

| 列 | 内容 |
|---|---|
| `year` | 年分 |
| `entry_no` | 年分の中の連番。確定したときに付ける |
| `entry_date` | 取引日 |
| `kind` | `OPENING`（開始）、`NORMAL`（通常）、`ADJUSTMENT`（決算）、`REVERSAL`（反対） |
| `description` | 摘要 |
| `state` | `BUILDING`、`POSTED` |
| `adjustment_type`、`target_year` | 決算の仕訳の種類（`DEPRECIATION`、`APPORTIONMENT`、`CONSUMPTION_TAX`）と、その計算の対象の年分 |
| `reverses_entry_id` | 反対仕訳のとき、打ち消す仕訳 |
| `corrects_entry_id` | 訂正後の仕訳のとき、元の仕訳 |
| `reason` | 訂正または取り消しの理由 |
| `actor`、`posted_at` | 登録した主体と日時 |

## journal_line

| 列 | 内容 |
|---|---|
| `entry_id`、`line_no` | 仕訳と行の番号 |
| `side` | `DEBIT`、`CREDIT` |
| `account_code` | 勘定科目 |
| `amount` | 円の金額。正の整数 |
| `partner_id` | 取引先 |
| `tax_category_code` | 税区分 |
| `tax_date` | 税率を決める日。既定は `entry_date` |
| `tax_rule_set_id` | `tax_date` で引いた消費税率 |
| `tax_amount` | 消費税額。税込の行では内訳の額 |
| `tax_parent_line_no` | 仮受消費税と仮払消費税の行のとき、本体の行 |
| `invoice_status` | 仕入の行の控除の根拠。`QUALIFIED`（適格請求書）、`LEDGER_ONLY`（帳簿だけでよい取引）、`TRANSITIONAL`（経過措置）、`NONE`（控除なし） |
| `simplified_category` | 売上の行の、簡易課税の事業区分 |
| `settles_line_id` | 負債の支払いの行のとき、計上した行。貸倒れの回収の行のとき、貸倒れの行 |
| `memo` | 行の補足 |

- 税区分、消費税率、`invoice_status`、`simplified_category` は、免税の年も記録する。
  - 課税事業者に変わるときの判定と、翌年の計算に使えるようにするため。
- `invoice_status` は、取引先の登録番号の期間と `tax_date` から初期値を入れ、利用者が直せる。選び方は[仕入税額控除](../../../tax/consumption-tax/purchase-credit.md)に従う。
- `tax_date` には、引き渡しを受けた日や引き渡した日を入れる。銀行の明細の日付が、税率や経過措置の割合が変わる日をまたいで遅れることがあるため。
  - 結び付いた利用明細があれば、その日付を初期値の候補にする。
  - 返品、値引き、貸倒れの行には、元の取引の日を入れる。
  - 売上と仕入の行では、`entry_date` と同じ年の日だけを許す。年が違う取引は、発生した年に計上するものであるため。

## document_handling

経費の仕訳に[証憑](../../shared/documents.md#document_link)のファイルが無いときの、証憑の扱い。利用者が決める。

| 列 | 内容 |
|---|---|
| `entry_id` | 仕訳。1 つの仕訳に 1 行まで |
| `handling` | `PAPER`（紙で保管している）、`NONE`（領収書は無い） |
| `reason` | 領収書が無い理由。`NONE` では必須とし、`PAPER` では持たない |
| `decided_at`、`actor` | 決めた日時と主体 |

- 対象は、経費の科目の行がある `NORMAL` の仕訳とする。打ち消された仕訳を除く。
- 有効な証憑が結び付いた仕訳は、この行が無くても、扱いが決まったものとする。
- 有効な証憑が無くなると、この行の扱いに戻る。行が無ければ、決まっていない状態に戻る。
- 仕訳の行は更新できないので、別のテーブルに持つ。変更と取り消しは `audit_log` に残す。
- 締めた年分の仕訳では、登録、変更、取り消しをトリガーで拒否する。
- 仕訳の登録では求めない。領収書が後から届くことがあるため。

## 貸借一致の担保

1. 仕訳を `BUILDING` で作る
2. 仕訳行を追加する
3. `POSTED` に変える。このとき、トリガーが次の条件を検査する
   - 借方と貸方の合計が等しい
   - 仕訳行が 2 行以上ある
   - `entry_date` が `year` の中にあり、帳簿の開始日以後である
   - 年分が `OPEN` である

- 3 つの手順は 1 つのトランザクションで行う。`BUILDING` の行は、ほかの処理から見えない。
- 集計は、`POSTED` だけを返すビューから行う。
- `POSTED` の仕訳と仕訳行の `UPDATE` と `DELETE` は、トリガーで拒否する。`POSTED` の仕訳に行を足すことも拒否する。
- `INSERT OR REPLACE` と `UPDATE OR REPLACE` で、ある行と同じキーを書くことも拒否する。REPLACE による削除では、既定では `DELETE` のトリガーが動かないため。

## 訂正と取り消し

- 取り消し：貸借を逆にした反対仕訳を追加する。
- 訂正：反対仕訳と、正しい内容の仕訳を、1 つのトランザクションで追加する。
- 反対仕訳の `entry_date` は、元の仕訳と同じ日にする。月ごとの集計が、訂正後の正しい値になるため。
- 1 つの仕訳を打ち消せるのは 1 回だけとする。`reverses_entry_id` の一意制約で守る。
- `settles_line_id` でほかの行から指されている仕訳は、訂正も取り消しもできない。先に、指している仕訳を取り消すか、一緒に取り消す。打ち消した行を指したまま残ることを防ぐため。
- 反対仕訳は取り消せない。戻すときは、同じ内容の仕訳を新しく登録する。
- 証憑の結び付けと、[証憑の扱い](#document_handling)は、訂正後の仕訳に写す。

## 優良な電子帳簿との対応

要件の正本は[優良な電子帳簿](../../../tax/blue-return/electronic-books.md)です。

| 要件 | 対応 |
|---|---|
| 訂正と削除の履歴 | 反対仕訳が、元の仕訳を `reverses_entry_id` で指す |
| 遅れて入力した事実の確認 | `entry_date` と `posted_at` の両方を帳簿に出す |
| 帳簿間の相互の関連 | `entry_no` を、すべての[帳簿](../calculation/financial-statements.md#帳簿)に共通で出す |
| 検索 | 取引日、金額、取引先の範囲指定と組み合わせ。[仕訳の API](../api/journal-entries.md#検索) |

- 訂正と削除の履歴は、入力の直後の訂正も含めて、すべて残す。履歴を省ける期間の規程を、利用者が作らずに済むため。
- 届出と、操作説明書などの備付けは利用者が行う。
