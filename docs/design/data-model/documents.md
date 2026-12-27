# 証憑

領収書、請求書、取込元のファイル、出力した書類を管理するテーブルです。ファイルの中身はオブジェクトストレージに置きます。

## document

| 列 | 内容 |
|---|---|
| `kind` | `RECEIPT`、`INVOICE_ISSUED`、`INVOICE_RECEIVED`、`IMPORT_FILE`、`CERTIFICATE`、`GENERATED`、`OTHER` |
| `received_as` | `ELECTRONIC`（電子データで受領）、`PAPER_COPY`（紙の写し） |
| `sha256` | 内容のハッシュ。オブジェクトの名前にも使う |
| `file_name`、`media_type`、`byte_size` | 元のファイル名、種類、大きさ |
| `transaction_date`、`amount`、`partner_id` | 検索に使う取引日、金額、取引先 |
| `voided_at`、`void_reason` | 無効にした日時と理由 |

- `RECEIPT`、`INVOICE_ISSUED`、`INVOICE_RECEIVED` は、検索に使う 3 項目を必須とする。
  - [電子取引のデータの保存](../../tax/blue-return/electronic-books.md)の検索の要件に合わせるため。
- `PAPER_COPY` は参照用の写しとする。紙の原本は利用者が保存する。
  - スキャナ保存の要件には対応しないため。画面でもそう示す。

## document_link

証憑を、仕訳、請求、固定資産、申告情報に結び付ける。1 つの証憑を複数の相手に、1 つの相手に複数の証憑を結び付けられる。

- 相手の種類ごとに外部キーの列を持ち、ちょうど 1 つだけが入ることを `CHECK` で守る。
- 結び付けの取り消しは、行を消さずに日時を入れる。

## オブジェクトの保存

- オブジェクトの名前は `documents/<sha256 の先頭 2 文字>/<sha256>` とする。
  - 内容が違えば名前も違うので、上書きが起きない。
- 登録の手順
  1. 受け取りながら大きさと SHA-256 を計算し、一時ファイルに置く
  2. オブジェクトストレージに保存する
  3. `document` の行を作る
- 3 で失敗しても、参照されないオブジェクトが残るだけで、帳簿には影響しない。
- 削除の API は持たない。誤って登録したものは無効にし、ファイルは残す。

## 受け付けるファイル

- 証憑は PDF、JPEG、PNG、HEIC、テキスト、CSV、メール（EML）とする。
- 種類は拡張子ではなく、内容の先頭で判定する。
- 1 ファイルの上限は 20 MB とする。スマートフォンの写真と数十ページの PDF が収まる大きさであるため。
- 渡すときは `Content-Disposition` と `X-Content-Type-Options: nosniff` を付ける。画面の中で開くのは PDF と画像だけとする。
  - 証憑に含まれるスクリプトを、app のオリジンで動かさないため。
