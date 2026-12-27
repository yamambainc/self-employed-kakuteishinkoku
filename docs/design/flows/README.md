# 流れ

ファイルの取込から締めまでの、処理の手順です。テーブルは[データモデル](../data-model/README.md)、入出力は[API](../api/README.md)に書きます。

1. [明細の取込](source-import.md)：ファイルを読み、明細と取引を作る
2. [取込アダプタ](import-adapters.md)：形式ごとの読み取り方
3. [取引の仕訳](posting.md)：取引から仕訳を作る
4. [売掛金の消込](settlement.md)：入金を請求に割り当てる
5. [締め](closing.md)：決算の仕訳を作り、年分を固定する
