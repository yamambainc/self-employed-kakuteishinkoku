# 前の版で作った内容

更新のテストに使う、前の版のアプリで作った内容です。名前、口座、金額はすべて架空です。

`contract-1.1/` は、[決算スナップショット](../../../../docs/design/books/snapshot/README.md)の契約の版 1.1 で作った内容です。

- `consumption-tax-sheets.json`：消費税の計算の入力ごとの、申告書と付表の欄の値。入力は `services/books/tests/consumption_tax_examples.py` で作る。
- `general.json`、`simplified.json` など：締めた決算の内容（`content`）と、そこから作った書類の値（`outputs`）。帳簿は `services/filing/tests/etax/test_old_closings.py` で作る。
- `books.sql`、`filing.sql`：`general` の帳簿で、決算を締め、申告を確定した状態のデータベース

直し方

- `content` と `.sql` は、新しい版で作り直さない。
- 欄の値と `outputs` は、様式の定義や欄の割り当ての誤りを直したときだけ、その欄を直す。
