# 申告サービスの API

パスは `/api/filing/v1` を省いて書きます。共通の決まりは[API の規約](../../shared/api-conventions.md)に従います。

| メソッドとパス | 内容 |
|---|---|
| `GET /filing-years`、`POST /filing-years` | 年分の一覧、作成 |
| `GET /filing-years/{year}` | 状態と、取り込んだ決算の情報 |
| `GET /filing-years/{year}/settings`、`PUT` 同じ | 設定の取得、変更 |
| `GET /filing-years/{year}/confirmations`、`POST` 同じ | 確認の一覧、登録 |
| `GET /filing-years/{year}/closing-status` | 決算サービスとの[照合](filing-years.md#get-filing-yearsyearclosing-status) |
| `POST /filing-years/{year}/closing-imports` | [決算の取込](filing-years.md#post-filing-yearsyearclosing-imports) |
| `GET /filing-years/{year}/filing-inputs` | 申告情報と、決算から作る案の取得 |
| `POST /filing-years/{year}/filing-inputs`、`PUT` と `DELETE` は `/{id}` | 申告情報の登録、変更、取り消し |
| `GET /loss-carryovers`、`POST`、`DELETE /loss-carryovers/{id}` | 繰越損失の一覧と、過去の損失の登録、取り消し |
| `GET /filing-years/{year}/calculation` | 計算の結果と根拠 |
| `GET /filing-years/{year}/finalization-check` | 確定の前の検査 |
| `POST /filing-years/{year}/finalize`、`POST /filing-years/{year}/unfinalize` | 申告の確定、確定の解除 |
| `GET /filing-years/{year}/reports`、`POST` 同じ | 書類の一覧と状態、確定した控えの保存のやり直し |
| `GET /filing-years/{year}/reports/{書類}.pdf` | [申告の控え](../output/README.md#申告の控え)の PDF |
| `GET /filing-years/{year}/etax-data/{手続}`、`POST` 同じ | [`.xtx`](filing-years.md#書類の出力) の取得、作成と保存 |
| `GET /filing-years/{year}/transcription/{書類}` | 書類ごとの[転記の一覧](filing-years.md#書類の出力) |
| `POST /documents`、`GET /documents` | 証憑の登録、一覧 |
| `GET /documents/{id}/content` | ファイルの取得 |
| `POST /documents/{id}/links`、`DELETE /documents/{id}/links/{linkId}` | 結び付け |
| `POST /documents/{id}/void` | 無効にする |
| `GET /tax-rules`、`GET /tax-rules/{code}?date=` | 申告に使う[税マスタの参照](../../shared/tax-master.md#参照) |
| `POST /backups`、`GET /backups` | バックアップ |
| `GET /backups/monthly`、`POST` 同じ | [毎月の自動のバックアップ](../../system/backup.md#毎月の自動のバックアップ)の状態、やり直し |
| `GET /backups/broken-documents`、`POST` 同じ、`POST` 同じ`/{id}/lost` | [壊れた証憑](../../system/backup.md#壊れた証憑)の一覧、ファイルの入れ直し、元のファイルが無いことの記録 |
| `GET /health` | 起動の確認 |

- 申告情報は、[`type`](../data-model/filing-inputs.md) で種類を分ける。
- 決算の取込と `.xtx` の取得は `?dry_run=true` を受け付ける。
- 主な入出力は[申告の年分の API](filing-years.md)に書く。
