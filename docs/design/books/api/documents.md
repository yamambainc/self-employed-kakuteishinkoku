# 証憑の API

領収書などのファイルを登録し、仕訳に結び付ける API です。保存のしかたは[証憑](../../shared/documents.md)に書きます。

## POST /documents

`multipart/form-data` で、ファイルと次の項目を送る。

| 項目 | 内容 |
|---|---|
| `file` | ファイル。[受け付ける種類と大きさ](../../shared/documents.md#受け付けるファイル)に従う |
| `kind`、`received_as` | 種類、受取り方 |
| `transaction_date`、`amount`、`partner_id` | 検索に使う取引日、金額、取引先。必須とする種類は[証憑](../../shared/documents.md#document)に従う |
| `journal_entry_id` | 同時に結び付ける仕訳。省くと、結び付けない |

- 登録と結び付けは、1 つのトランザクションで行う。結び付けられなければ、登録もしない。登録だけが済んだ状態に、利用者が気付かないことを防ぐため。
- 送った取引日、金額、取引先が、仕訳と違っていてもよい。支払いの日や、手数料を足した額は、領収書と違うため。

| `code` | 状態コード | 条件 |
|---|---|---|
| `search_fields_required` | 422 | 必須の取引日、金額、取引先が無い |
| `unknown_partner` | 422 | 取引先が無い |
| `unsupported_file_type`、`empty_file` | 422 | 受け付けない種類である、または空である |
| `file_too_large` | 413 | 大きさの上限を超える |
| `not_found` | 404 | 仕訳が無い |
| `already_reversed` | 409 | 打ち消された仕訳か、反対仕訳である |

## POST /documents/{id}/links

`journal_entry_id` を送り、登録済みの証憑を仕訳に結び付ける。仕訳についての誤りは、登録と同じとする。

- 無効にした証憑では `document_voided`（409）とする。

## GET /journal-entries/document-candidates

証憑を結び付ける仕訳の候補を返す。結び付けはせず、利用者が選ぶ。

| 項目 | 内容 |
|---|---|
| `date`、`amount` | 証憑の取引日と金額。省くと、並び順に使わない |
| `q` | 摘要と、行の取引先の名前の部分一致 |
| `limit` | 返す件数。既定は 20、上限は 50 |

- 手入力の仕訳も、取引から作った仕訳も返す。
- 打ち消された仕訳、反対仕訳、開始仕訳は返さない。
- 次の順に並べる。
  1. 金額が `amount` と同じ
  2. [証憑の状態](journal-entries.md#証憑の状態)が `UNDECIDED`、`PAPER` か `NONE`、`NOT_REQUIRED`、`ATTACHED` の順
  3. `date` との差が小さい
  4. `amount` との差が小さい
  5. 取引日が新しい
- 金額は、仕訳の合計と、税込の各行のうち、近いほうで比べる。振込手数料を足して払った仕訳では、合計が領収書の額と違うため。
- 応答の `items` は仕訳、`total` は `limit` で省いたものを含む件数とする。
