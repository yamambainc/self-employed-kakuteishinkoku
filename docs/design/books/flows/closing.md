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

- 1 は利用者が決算仕訳として登録する。貸倒引当金は、前年に繰り入れた額の戻し入れも登録する。
- 2 から 4 は `books` が内容を示し、利用者が確認して登録する。
- 消費税の計算を止めている年分では、4 を[利用者が登録](../calculation/consumption-tax.md#計算を止める条件)する。
- 2 から 4 を登録したあとに元の数字が変わったら、作り直しが必要なことを示す。反対仕訳と新しい仕訳で置き換える。

## 締めの前の検査

次のどれかがあれば、締められない。締めを妨げる条件は、これですべてとする。

- 仕訳していない取引、または明細の期間の欠け
- [証憑の扱い](../data-model/journal.md#document_handling)が決まっていない経費の仕訳
- `LEDGER` の取込元で、年末の明細の残高と帳簿の残高の違い
  - 残高を持たない形式では、年末の日付の[残高の確認](../data-model/source-lines.md#source_balance_confirmation)と比べる。確認が無ければ締められない。
- 登録していない減価償却と按分の仕訳
- [作り直しが必要](#決算の仕訳)な、減価償却、按分、消費税の仕訳。免税に変えた年分に残っている精算の仕訳も含む
- 課税事業者の年分で、消費税を計算できない入力の不足。[計算を止める条件](../calculation/consumption-tax.md#計算を止める条件)は含まない
- 納付額を[この年分に計上する](../calculation/consumption-tax.md#精算の仕訳)設定の年分で、消費税の仕訳の登録が無い
- 経理方式と、消費税の行の分け方が合わない仕訳
- 仮受消費税、仮払消費税、仮払金（中間納付）のどれかの、0 でない残高
- 少額減価償却資産の特例の、[年間の限度額](../calculation/depreciation.md#少額の資産の判定)の超過
- 前年に繰り入れた貸倒引当金の、戻し入れの漏れか、戻し過ぎ
- [限度額](../data-model/statement-details.md#statement_detail)を超える貸倒引当金の繰り入れ
- 貸借対照表の貸借の不一致
- 固定資産の償却費の合計または期末の未償却残高の合計と、科目の金額の食い違い
- [決算書の内訳](../data-model/statement-details.md#科目の残高との検査)と、科目の残高の食い違い
- [`report_line` の一覧](../snapshot/statement-items.md#report_line)で、使えず行き先も無い行の残高、または追加用の行に入る数か、名前の長さを超えた科目
- [設定](../data-model/fiscal-year.md#設定で変わるもの)と合わない仕訳
- 免税の設定なのに、登録日がその年の末日以前の登録番号がある
  - 適格請求書発行事業者の登録を受けている間は、課税売上高にかかわらず課税事業者になるため。
- [確認](../data-model/fiscal-year.md#fiscal_year_confirmation)の未回答。免税の年分の `OTHER_TAXABLE_SALES` を除く
  - 青色申告の承認や消費税の届出が無いまま申告すると、控除や納税の誤りになるため。
- `BLUE_RETURN_APPROVAL` または `CONSUMPTION_TAX_NOTICE` への `NO` の答え。設定を直すよう示す
- 締めていない前の年分
- 計算に要る税マスタの欠け
- [データの検査](../data-model/README.md#履歴と検査)で見つかった、仕訳の貸借、参照先、取引と仕訳の対応の誤り

次のものは示すだけで、締めを妨げない。

- 未結付の `DETAIL` の明細。金額は `LEDGER` の側で計上されるため
- 証憑が結び付いていない経費
- 残高が 0 でない資金移動中の科目
- 設定の中間納付の額と、帳簿の[中間納付](../calculation/consumption-tax.md#中間納付)の額の差
- 消費税の計算を止めていることと、その理由
- `OTHER_TAXABLE_SALES` の「あり」の答えと、免税の年分の未回答
- [固定資産かもしれない経費](../data-model/fixed-assets.md#固定資産かもしれない経費)のうち、確かめていないもの
- [設定の検査](../data-model/fiscal-year.md#設定の検査)で見つかった、税制の条件に合わない設定と、入力が無く判定できない条件
- 廃業していない年分の、12 月 31 日より前の締め
- 証憑のファイルの欠け、または `objectstore` の停止で有無を確かめられないこと

## 締めの処理

- 年分を `CLOSED` にし、`FINAL` の[決算スナップショット](../snapshot/README.md)を作る。1 つのトランザクションで行う。
- [帳簿](../output/ledgers.md)を保存し、[バックアップ](../../system/backup.md)を取る。
- 帳簿の保存やバックアップに失敗しても、締めは有効とする。画面に示し、[やり直せる](../../system/backup.md#自動のバックアップに失敗したとき)ようにする。

## 締めの解除

- 理由の入力を必須とする。
- 後の年分が締められているときは、新しい年分から順に解除する。
  - 期首残高が変わると、後の年分の決算も変わるため。
- 現在の決算スナップショットに `withdrawn_at` を入れる。内容と保存した帳簿は消さない。
- この決算をもとに作った申告の書類を、作り直す必要があることを、いつも示す。
