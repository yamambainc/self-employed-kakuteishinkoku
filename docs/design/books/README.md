# 決算サービス

明細の取込から決算の締めまでを受け持つサービス `books` の設計です。このサービスだけで、帳簿と財務の表示に使えます。

## データモデル

テーブルの一覧は[データモデル](data-model/README.md)に書く。

## 流れ

1. [明細の取込](flows/source-import.md)：ファイルを読み、明細と取引を作る
2. [同じかもしれない明細](flows/similar-lines.md)：同じ取引かを利用者に確かめる
3. [取込アダプタ](flows/import-adapters.md)：形式ごとの読み取り方
4. [対応づけで読む形式](flows/mapped-formats.md)：利用者が登録した列の対応で読む
5. [取引の仕訳](flows/posting.md)：取引から仕訳を作る。同じ相手の取引は[まとめて仕訳](flows/bulk-posting.md)できる
6. [売掛金の消込](flows/settlement.md)：入金を請求に割り当てる
7. [決算の締め](flows/closing.md)：決算の仕訳を作り、年分を固定する

## 計算

1. [減価償却](calculation/depreciation.md)
2. [家事按分](calculation/apportionment.md)
3. [貸借対照表と損益計算書](calculation/financial-statements.md)
4. [消費税](calculation/consumption-tax.md)

## 出力

- [決算スナップショット](snapshot/README.md)：確定した決算を渡す契約
- [帳簿の出力](output/ledgers.md)：PDF と CSV

## API と画面

- [API の一覧](api/endpoints.md)
- [画面](../screens/README.md#決算の画面)

## 扱わないこと

- 事業以外の所得、所得控除、所得税の計算
- 青色申告特別控除と、白色申告の事業専従者控除の計算
- 税務署に出す書類の作成
- 専従者と家族の個人の情報

[優良な電子帳簿](data-model/journal.md#優良な電子帳簿との対応)の要件のうち、仕訳帳と総勘定元帳の履歴、相互の関連、検索、出力は、このサービスだけで満たす。
