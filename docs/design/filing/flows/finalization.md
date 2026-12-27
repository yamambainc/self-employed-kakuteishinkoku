# 申告の確定

申告情報と計算の結果を固定し、提出する書類を作る処理です。

```mermaid
sequenceDiagram
  actor User as 利用者
  participant Filing as filing
  participant Books as books
  participant DB as filing の SQLite
  participant Store as objectstore
  User->>Filing: 確定の前の検査
  Filing->>Books: 現在の版の情報
  Filing-->>User: 残っている作業
  User->>Filing: 確定
  Filing->>Books: 現在の版の情報
  Filing->>DB: 計算の結果と繰越損失
  Filing->>Store: 書類
  Filing-->>User: 確定の結果
```

## 確定の前の検査

次のどれかがあれば、確定できない。

- 取り込んだ決算が無い、または `TRIAL` である
- [照合](closing-import.md#決算サービスとの照合)の結果が「最新」でない
  - 決算サービスに接続できないときも確定しない。古い決算で確定することを防ぐため。
- 答えていない[確認](../data-model/filing-year.md#filing_year_confirmation)（[送信の確認](../data-model/filing-year.md#送信の確認)を除く）、または[対応していない条件](../README.md#対応していない条件)があるという答え
- 書類の必須の欄に値が無い
- 計算の[検算](../calculation/income-tax.md#検算)の不一致
- 確定していない前の年分
- 計算に要る税マスタの欠け

次のものは、利用者が確認しなければ確定できない。

- 前の年分の決算の[照合](closing-import.md#決算サービスとの照合)の結果が「最新」でない
  - 前の年分の繰越損失が、古い決算の額のままであることがあるため。前の年分を直すかどうかは利用者が決める。

次のものは示すだけで、確定を妨げない。

- 青色申告特別控除の、足りない条件
- 消費税の申告書を作れない年分
- 不動産所得があるのに、決算の「帳簿に無い課税売上げ」の答えが「なし」であること
- 控除証明書が結び付いていない控除

## 確定の処理

1. 決算サービスの現在の版を、もう一度照合する
2. 年分を `FINALIZED` にし、`calculation_run` を固定し、[繰越損失](../data-model/loss-carryovers.md)の行を作る。1 つのトランザクションで行う
3. [書類](../output/README.md)の確定版を保存する。[スキーマ](../output/etax-schema.md)が無ければ控えだけを保存し、`.xtx` を保存しなかったことを示す。[申告期限の後](../output/README.md#申告期限を過ぎたとき)に `.xtx` を作らないときも同じとする
4. `filing` の[バックアップ](../../system/backup.md#2-つのサービスの組)を取る

- 3 と 4 に失敗しても、確定は有効とする。画面からやり直せる。
- 1 のあとに決算が締め直されても、確定は取り消さない。次の照合で新しい決算があることを示す。

## 確定の解除

- 理由の入力を必須とする。
- 後の年分が確定しているときは、新しい年分から順に解除する。
  - 繰越損失が変わると、後の年分の税額も変わるため。
- 前に固定した計算の結果と、保存した書類は消さない。
- 提出したあとなら、修正申告または更正の請求が要る可能性を示す。
