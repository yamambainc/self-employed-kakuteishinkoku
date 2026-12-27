# 計算の記録

申告の確定で固定した、計算の入力、結果、根拠を持つテーブルです。確定の前は保存せず、開くたびに計算します。

## calculation_run

| 列 | 内容 |
|---|---|
| `year` | 年分 |
| `closing_import_id` | 使った[取り込んだ決算](closing-import.md) |
| `input_json` | 設定、申告情報、繰越損失 |
| `result_json` | 書類の欄に対応する値と、[計算の根拠](../../shared/arithmetic.md#計算の根拠) |
| `input_hash` | 決算の内容、`input_json`、`result_json` から作るハッシュ |

- 確定した年分の書類を作るときは計算し直し、`input_hash` が同じことを確かめる。違えば書類を作らず、保存した控えを使うか、確定を解除するよう示す。
  - ツールの更新で計算や税マスタが変わったときに、確定した申告と違う金額の書類を作ることを防ぐため。
- 決算の金額の根拠は、決算スナップショットの `tax_rules` と `traces` を示す。
- `TRIAL` の決算を使った行は作れない。トリガーで守る。
- 行の変更と削除は、トリガーで拒否する。

## generated_report

保存した[確定版](../output/README.md#出力できる状態)の `.xtx` と控えごとに 1 行を持つ。

| 列 | 内容 |
|---|---|
| `document_id` | 保存した[ファイル](../../shared/documents.md) |
| `report` | 書類の種類。`.xtx` か控えか |
| `closing_import_id` | もとにした決算 |
| `calculation_run_id` | もとにした計算。申告の確定の前に作った消費税の `.xtx` では空 |
| `procedure_version` | `.xtx` に使った[手続の版](../output/etax-schema.md#版の組)。控えでは空 |

- 行の変更と削除は、トリガーで拒否する。
- 保存した `.xtx` を開くときに、`procedure_version` が、その日に使う版と違えば、作り直しを促す。
