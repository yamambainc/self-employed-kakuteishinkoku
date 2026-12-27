# 全体の構成

利用者のマシンの Docker 上で動く、2 つのサービスと、入口と保管のコンテナの構成です。

```mermaid
flowchart LR
  Browser[ブラウザ] --> Gateway
  Agent[API クライアント] --> Gateway
  subgraph Docker
    Gateway[gateway] --> Books[books]
    Gateway --> Filing[filing]
    Filing --> Books
    Books --> BooksDB[(books の SQLite)]
    Filing --> FilingDB[(filing の SQLite)]
    Books --> Store[objectstore]
    Filing --> Store
  end
```

- [配置と接続の制限](deployment.md)
- [技術の選定](technology.md)
- [バックアップと復元](backup.md)

## サービスの境界

| サービス | 受け持つこと | 出す結果 |
|---|---|---|
| [`books`](../books/README.md)（決算） | 明細、取引、仕訳、証憑、売掛金、固定資産、消費税の計算、決算の締め | 帳簿、財務の表示、[決算スナップショット](../books/snapshot/README.md) |
| [`filing`](../filing/README.md)（申告） | 事業以外の所得、所得控除、損益通算、繰越損失、所得税の計算、申告の確定 | 税務署に出す書類、`.xtx`、転記の一覧 |

- `books` が出す所得は、青色申告特別控除と事業専従者控除を引く前の金額までとする。
  - 控除の額は、電子帳簿の届出やほかの所得で決まるため。
- 税務署に出す書類は、決算書と消費税の申告書も含めて `filing` が作る。
  - 国税庁の様式とスキーマの管理を 1 か所にし、`.xtx` に決算書と申告書を一緒に入れるため。
- どちらも、自分のデータベース、API、マイグレーションを持つ。相手のデータベースを読まない。

## 依存の向き

- `filing` が `books` の API を呼ぶ。`books` は `filing` を呼ばず、存在も前提にしない。
- `filing` が呼ぶのは、決算スナップショットを読む API だけとする。
- `filing` は、取り込んだ決算スナップショットの写しで計算する。計算のたびに `books` を呼ばない。
- メッセージキュー、サービスディスカバリ、分散トランザクションは使わない。
  - 受け渡しは利用者の操作で始まる読み取りだけで、2 つのデータベースを同時に書く処理が無いため。

## 片方が止まっているとき

| 状態 | 動き |
|---|---|
| `filing` が止まっている | `books` のすべての機能が使える |
| `books` が止まっている | `filing` は、取込済みの決算での計算、申告情報の入力、確定した書類の出力（[最新か確認できないことを示す](../filing/output/README.md#決算との照合)）ができる。決算の取込と申告の確定はできない |
| `objectstore` が止まっている | 次の操作だけがエラーになる。証憑の登録とファイルの取得、明細の取込、確定版の `.xtx` と控えの出力、保存した帳簿と書類の取得、バックアップ |

- 明細の取込がエラーになるのは、元のファイルも保存するため。`dry_run` は使える。
- `objectstore` が止まっていても、決算の締めと申告の確定はできる。帳簿と書類の保存とバックアップは、[後からやり直す](../books/flows/closing.md#締めの処理)。

## リポジトリの構成

1 つのリポジトリに、サービスと共有ライブラリを置く。

| ディレクトリ | 内容 |
|---|---|
| `services/books`、`services/filing` | 各サービス。互いのコードを import しない |
| `packages/taxrules` | 税マスタの YAML、テーブルの定義、期間で引く処理 |
| `packages/arithmetic` | 金額、率、端数処理 |
| `packages/platform` | データベースの接続、API の規約、証憑の保存、変更の履歴 |
| `packages/closing_contract` | 決算スナップショットの型と、版の変換 |
| `web` | 画面 |

- 共有ライブラリは、サービスのコードを import しない。
- `packages/platform` の import 名は `service_platform` とする。`platform` は Python の標準モジュールの名前と重なるため。

サービスの内部は次のパッケージに分ける。依存は上から下への一方向とする。

| パッケージ | 役割 |
|---|---|
| `api` | FastAPI のルータ、入出力の型、エラーの変換 |
| `usecase` | トランザクションの単位になる操作 |
| `store` ほか | 保存、取込アダプタ、書類の描画、ほかのサービスの呼び出し |
| `domain` | 計算と判定 |

- `domain` は、データベースにもファイルにも時刻にも触れない関数で書く。
  - 入力と結果だけでテストできるようにするため。
