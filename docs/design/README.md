# 設計

[要件](../requirements/README.md)と[税制](../tax/README.md)を、どう実現するかを決めた資料です。
実装する人と、設計をレビューする人が読みます。

次の順に読みます。

1. [構成](architecture/README.md)：コンテナ、技術の選定、配置、バックアップ
2. [データモデル](data-model/README.md)：テーブルの列と、データベースで守る制約
3. [流れ](flows/README.md)：取込、仕訳、消込、締めの手順
4. [計算](calculation/README.md)：償却、決算書、申告書の計算と端数処理
5. [API](api/README.md)：共通の規約と、主な API の入出力
6. [書類の出力](output/README.md)：PDF と e-Tax データの作り方と、様式の欄への割り当て
7. [画面](screens/README.md)：画面の一覧とワイヤフレーム
8. [テスト方針](testing.md)

## 用語

| 用語 | 意味 | テーブル |
|---|---|---|
| 取込元 | 明細を出す口座またはカード | `import_source` |
| 明細 | 取込元のファイルに現れた 1 件 | `source_line` |
| 取引 | お金の動き 1 つ。1 件以上の明細が結び付く | `transaction` |
| 仕訳 | 取引や決算の記帳。2 行以上の仕訳行を持つ | `journal_entry` |
| 仕訳行 | 仕訳の借方または貸方の 1 行 | `journal_line` |
| 証憑 | 領収書、請求書など、取引の根拠になるファイル | `document` |
| 請求 | 取引先に対する売掛金 1 件 | `invoice` |
| 消込 | 入金を請求に割り当てること | `settlement` |
| 年分 | 申告の対象になる暦年 | `tax_year` |
| 年分の設定 | 青色と白色、消費税の扱いなど、年分ごとの選択 | `tax_year_setting` |
| 税マスタ | 適用期間を持つ、税の数値の表 | `tax_rule_set` |
| 繰越損失 | 控除しきれず、翌年以後に差し引く損失 | `loss_carryover` |
| 締め | 年分の仕訳と設定を変更できなくすること | `tax_year_event` |
