# 決算の締め

年分の決算の仕訳を作り、帳簿を固定して、決算スナップショットを作る処理です。

```mermaid
sequenceDiagram
  actor User as 利用者
  participant Books as books
  participant DB as SQLite
  participant Store as objectstore
  User->>Books: 締めの前の検査
  Books-->>User: 残っている作業
  User->>Books: 決算の仕訳
  Books->>DB: 仕訳
  User->>Books: 締め
  Books->>DB: 締めの記録と決算スナップショット
  Books->>Store: 帳簿
  Books-->>User: 締めの結果
```

## 決算の仕訳

次の順で作る。前の仕訳の結果を、後の計算が使うため。

1. 売上と経費の発生日の修正（未払金、前払費用など）と、貸倒引当金
2. 減価償却。[計算](../calculation/depreciation.md)の結果から作る
3. 家事按分。[按分の計算](../calculation/apportionment.md)の結果から作る
4. 消費税。[計算](../calculation/consumption-tax.md)の結果から作る

- 1 は利用者が決算仕訳として登録する。貸倒引当金は、前年に繰り入れた額の戻し入れが済んでいるかを検査する。
- 2 から 4 は `books` が内容を示し、利用者が確認して登録する。
- 消費税の計算を止めている年分では、4 を[利用者が登録](../calculation/consumption-tax.md#計算を止める条件)する。
- 登録したあとに元の数字が変わったら、作り直しが必要なことを示す。反対仕訳と新しい仕訳で置き換える。

## 締めの前の検査

次のどれかがあれば、締められない。

- 仕訳していない取引、または明細の期間の欠け
- `LEDGER` の取込元で、年末の明細の残高と帳簿の残高の違い
  - 残高を持たない形式では、年末の日付の[残高の確認](../data-model/source-lines.md#source_balance_confirmation)と比べる。確認が無ければ締められない。
- 登録していない減価償却と按分の仕訳
- 課税事業者の年分で、消費税の仕訳の登録も、[この年分に計上しないことの確認](../calculation/consumption-tax.md#精算の仕訳)も無い
- 貸借対照表の貸借の不一致
- [決算書の内訳](../data-model/statement-details.md#科目の残高との検査)と、科目の残高の食い違い
- [`report_line` の一覧](../snapshot/statement-items.md#report_line)の、その年分で使える行に入らない科目
- [設定](../data-model/fiscal-year.md#設定の検査)と合わない仕訳、または答えていない[確認](../data-model/fiscal-year.md#fiscal_year_confirmation)。`OTHER_TAXABLE_SALES` の未回答は除く
- 締めていない前の年分
- 計算に要る税マスタの欠け

次のものは示すだけで、締めを妨げない。

- 未結付の `DETAIL` の明細。金額は `LEDGER` の側で計上されるため
- 証憑が結び付いていない経費
- 残高が 0 でない資金移動中の科目
- 設定の中間納付の額と、帳簿の[中間納付](../calculation/consumption-tax.md#中間納付)の額の差
- 帳簿に無い課税売上げの確認の未回答と、「あり」の答え
- 青色申告の承認や消費税の届出など、利用者の確認が要る税制の条件

## 締めの処理

- 年分を `CLOSED` にし、`FINAL` の[決算スナップショット](../snapshot/README.md)を作る。1 つのトランザクションで行う。
- [帳簿](../output/ledgers.md)を保存し、[バックアップ](../../system/backup.md)を取る。
- 帳簿の保存やバックアップに失敗しても、締めは有効とする。画面からやり直せる。

## 締めの解除

- 理由の入力を必須とする。
- 後の年分が締められているときは、新しい年分から順に解除する。
  - 期首残高が変わると、後の年分の決算も変わるため。
- 現在の決算スナップショットに `withdrawn_at` を入れる。内容と保存した帳簿は消さない。
- この決算をもとに申告を済ませている場合は、修正申告または更正の請求が要る可能性を、いつも示す。
