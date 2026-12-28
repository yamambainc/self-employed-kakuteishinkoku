# 年分と決算の API

設定の変更、決算の仕訳、締め、決算スナップショットの API です。処理は[決算の締め](../flows/closing.md)に書きます。

## PUT /fiscal-years/{year}/settings

[設定](../data-model/fiscal-year.md)の全項目を送る。

- 応答は、保存した年分とする。
- 列の組み合わせの誤りは `invalid_setting`（422）とし、保存しない。
- 税制の条件に合わない設定も、組み合わせが正しければ保存する。理由は `settings-check` で示す。

## GET /fiscal-years/{year}/settings-check

年分の設定が、税制の条件や、登録済みの仕訳と資産に合うかを返す。

- `items` は、[締めの前の検査](#get-fiscal-yearsyearclosing-check)と同じ形で、合わないものと判定できないものだけを入れる。
- `mismatched_entry_count` は、申告の種類で使えない科目か、経理方式と違う分け方の仕訳の件数とする。`GET /journal-entries?mismatched_year=` で、その一覧を返す。

## GET、POST /fiscal-years/{year}/adjustments/{種類}

種類は `depreciation`、`apportionment`、`consumption-tax` とする。

- `GET` は、計算から作る仕訳、登録済みの仕訳、計算できない理由、登録の状態、`input_hash` を返す。
- `POST` は、計算の結果から決算の仕訳を作る。登録済みの仕訳のうち、計算と違うものだけを置き換える。
- 入力は `expected_input_hash` とし、`GET` の応答の `input_hash` を入れる。
  - 確認した内容と違う仕訳が登録されることを防ぐため。

| `status` | 意味 |
|---|---|
| `NONE` | 対象が無い |
| `MISSING` | 登録していない |
| `STALE` | 計算が変わり、作り直しが要る |
| `CURRENT` | 計算と同じ内容で登録してある |

| `code` | 状態コード | 条件 |
|---|---|---|
| `calculation_changed` | 409 | 計算の入力が変わっている |
| `calculation_not_possible` | 409 | 前の年分の償却の結果が無いなど、計算できない資産がある |
| `consumption_tax_not_calculable` | 409 | 消費税の計算を止めている。理由を返す |

## GET /fiscal-years/{year}/closing-check

```json
{
  "year": 2026,
  "can_close": false,
  "items": [
    {"code": "unposted_transactions", "name": "未仕訳の取引", "status": "BLOCKER", "count": 4, "message": "4 件", "link": "/books/transactions"},
    {"code": "expenses_without_document", "name": "証憑の無い経費", "status": "BLOCKER", "count": 2, "message": "2 件。ファイルを付けるか、紙で保管しているか、領収書が無いかを決めてください", "link": "/books/journal-entries?undocumented=1"},
    {"code": "unlinked_details", "name": "未結付の利用明細", "status": "NOTICE", "count": 5, "message": "5 件", "link": "/books/transactions?tab=lines"},
    {"code": "unbalanced", "name": "貸借", "status": "OK", "count": 0, "message": "一致", "link": null}
  ]
}
```

- すべての条件を返す。`BLOCKER` は締めを妨げる条件、`NOTICE` は示すだけの条件とする。
- `link` は、直す画面のパスとする。

## POST /fiscal-years/{year}/close と reopen

- 締められない条件が残っていれば `closing_blocked`（409）とし、`blockers` を返す。
- `close` の応答には、作った決算スナップショットの `id` と `revision` を含める。
- 帳簿とバックアップを保存できなくても、`close` は成功とする。`POST /fiscal-years/{year}/closing-files` で、足りない帳簿だけを保存し直す。バックアップが取れたかは `GET /backups` の `created_at` で分かり、`POST /backups` で取り直す。
- `reopen` は `reason` を必須とする。後の年分が締められていれば `later_year_closed`（409）とする。

## 決算スナップショット

| メソッドとパス | 内容 |
|---|---|
| `GET /fiscal-years/{year}/snapshots` | `FINAL` の版の一覧。`withdrawn_at`、解除の理由、保存した帳簿と、締めた後の[源泉徴収税額の差](../data-model/receivables.md#源泉徴収税額の集計)、[消費税の値の違い](../screens/closing.md#締め)を含む |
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
  "contract_version": "1.1",
  "content_sha256": "9f2c…",
  "created_at": "2027-02-20T01:15:00Z",
  "withdrawn_at": null,
  "income_before_deductions_amount": 3150000
}
```

- `TRIAL` では、`id` と `revision` を空にする。
- 内容は、保存したバイト列をそのまま返す。`TRIAL` の内容にも、`content_sha256` を応答ヘッダ `X-Content-SHA256` で付ける。
- 取り下げた版の情報と内容も返す。

| `code` | 状態コード | 条件 |
|---|---|---|
| `no_current_snapshot` | 404 | 締めていない、または解除している |
| `trial_not_available` | 409 | 貸借の不一致など、`TRIAL` を作れない条件がある |
