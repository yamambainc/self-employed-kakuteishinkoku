# 計算の記録

申告の計算の結果と根拠を持つテーブルです。書類、画面、転記の一覧は、同じ記録から作ります。書類の間で金額がずれることを防ぐためです。

## calculation_run

| 列 | 内容 |
|---|---|
| `year` | 年分 |
| `closing_import_id` | 使った[取り込んだ決算](closing-import.md) |
| `input_hash` | 決算の内容、設定、申告情報、繰越損失、税マスタ、申告期限を過ぎたかどうか、所得税の送信の確認の答えから作るハッシュ |
| `result_json` | 書類の欄に対応する値 |
| `trace_json` | [計算の根拠](../../shared/arithmetic.md#計算の根拠) |
| `is_final` | 申告の確定で固定した結果か |

- 書類を作るときに `input_hash` が今の入力と違えば、計算し直す。
- 決算の金額の根拠は、決算スナップショットの `tax_rules` と `traces` を示す。
- `TRIAL` の決算を使った結果は、`is_final` にできない。`CHECK` とトリガーで守る。
- `is_final` の行の変更と削除は、トリガーで拒否する。

## generated_report

保存した[確定版](../output/README.md#出力できる状態)の `.xtx` と控えごとに 1 行を持つ。

| 列 | 内容 |
|---|---|
| `document_id` | 保存した[ファイル](../../shared/documents.md) |
| `report` | 書類の種類。`.xtx` か控えか |
| `closing_import_id` | もとにした決算 |
| `calculation_run_id` | もとにした計算。消費税の申告書では空 |
| `procedure_version` | `.xtx` に使った[手続の版](../output/etax-schema.md#版の組)。控えでは空 |

- 行の変更と削除は、トリガーで拒否する。
- 保存した `.xtx` を開くときに、`procedure_version` が、その日に使う版と違えば、作り直しを促す。
