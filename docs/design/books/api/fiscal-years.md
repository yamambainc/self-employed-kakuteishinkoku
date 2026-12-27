# 年分と決算の API

設定の変更、決算の仕訳、締め、決算スナップショットの API です。処理は[決算の締め](../flows/closing.md)に書きます。

## PUT /fiscal-years/{year}/settings

[設定](../data-model/fiscal-year.md)の全項目を送る。

- 応答は、保存した設定、税制の条件の検査の結果、設定と合わない仕訳の件数とする。
- 列の組み合わせの誤りは `invalid_setting`（422）とし、保存しない。
- 利用者の確認が要る条件は、保存したうえで `findings` に返す。

## POST /fiscal-years/{year}/adjustments/{種類}

種類は `depreciation`、`apportionment`、`consumption-tax` とする。

- 計算の結果から決算の仕訳を作る。すでにあれば作り直す。
- 入力は `expected_input_hash` とし、`dry_run` の応答の値を入れる。
  - 確認した内容と違う仕訳が登録されることを防ぐため。

| `code` | 状態コード | 条件 |
|---|---|---|
| `calculation_changed` | 409 | 計算の入力が変わっている |
| `consumption_tax_not_calculable` | 409 | 消費税の計算を止めている。理由を返す |

## GET /fiscal-years/{year}/closing-check

```json
{
  "can_close": false,
  "blockers": [
    {"code": "unposted_transactions", "count": 4, "link": "/books/transactions?status=unposted&year=2026"}
  ],
  "notices": [
    {"code": "expenses_without_document", "count": 2, "link": "/books/journal-entries?has_document=false&year=2026"}
  ]
}
```

- `link` は画面のパスとする。

## POST /fiscal-years/{year}/close と reopen

- 締められない条件が残っていれば `closing_blocked`（409）とし、`blockers` を返す。
- `close` の応答には、作った決算スナップショットの `id` と `revision` を含める。
- `reopen` は `reason` を必須とする。後の年分が締められていれば `later_year_closed`（409）とする。

## 決算スナップショット

| メソッドとパス | 内容 |
|---|---|
| `GET /fiscal-years/{year}/snapshots` | `FINAL` の版の一覧。`withdrawn_at` を含む |
| `GET /fiscal-years/{year}/snapshots/current` | 現在の版の情報 |
| `GET /snapshots/{id}` | 指定した版の情報 |
| `GET /snapshots/{id}/content` | 内容 |
| `GET /fiscal-years/{year}/trial-snapshot` | 今の帳簿から作った `TRIAL` の情報と `trial_notes` |
| `GET /fiscal-years/{year}/trial-snapshot/content` | 今の帳簿から作った `TRIAL` の内容 |

版の情報

```json
{
  "id": "0199…",
  "year": 2026,
  "kind": "FINAL",
  "revision": 2,
  "contract_version": "1.0",
  "content_sha256": "9f2c…",
  "created_at": "2027-02-20T01:15:00Z",
  "withdrawn_at": null
}
```

- `TRIAL` では、`id` と `revision` を空にする。
- 内容は、保存したバイト列をそのまま返す。`TRIAL` の内容にも、`content_sha256` を応答ヘッダ `X-Content-SHA256` で付ける。
- 取り下げた版の情報と内容も返す。

| `code` | 状態コード | 条件 |
|---|---|---|
| `no_current_snapshot` | 404 | 締めていない、または解除している |
| `trial_not_available` | 409 | 貸借の不一致など、`TRIAL` を作れない条件がある |
