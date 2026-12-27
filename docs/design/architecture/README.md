# 構成

利用者のマシンの Docker 上で動く、2 つのコンテナの構成です。

```mermaid
flowchart LR
  Browser[ブラウザ] --> App
  Agent[API クライアント] --> App
  subgraph Docker
    App[app] --> DB[(SQLite)]
    App --> Store[objectstore]
    Store --> Files[(オブジェクト)]
    App --> Backup[(バックアップ)]
  end
```

- [技術の選定](technology.md)
- [データベースの接続](database.md)
- [配置と接続の制限](deployment.md)
- [バックアップと復元](backup.md)

## app

- FastAPI の 1 つのプロセスで、API と画面の静的ファイルを同じオリジンから配信する。
  - CORS の設定が要らず、接続元の制限も 1 か所で済む。
- SQLite を開くのは app だけとする。
- 帳簿への書き込みは、画面からも外部の API クライアントからも、同じ API を通す。

内部は次のパッケージに分ける。依存は上から下への一方向とする。

| パッケージ | 役割 |
|---|---|
| `api` | FastAPI のルータ、入出力の型、エラーの変換 |
| `usecase` | トランザクションの単位になる操作 |
| `store`、`importer`、`pdf` | 保存、取込アダプタ、書類の描画 |
| `domain` | 仕訳、売掛金、固定資産、所得税、消費税の計算 |

- `domain` は、データベースにもファイルにも時刻にも触れない関数で書く。
  - 入力と結果だけでテストできるようにするため。

## objectstore

- 証憑、取込元ファイル、出力した PDF を保管する S3 互換のコンテナ。
- app だけが接続する。ブラウザには app を経由してファイルを渡す。
  - 接続を許す相手を増やさず、署名付き URL の管理も省くため。
