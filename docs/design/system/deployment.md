# 配置と接続の制限

`docker compose up` で全体を起動するための、コンテナとボリュームの決まりです。

## compose

| コンテナ | イメージ | 公開ポート | ボリューム |
|---|---|---|---|
| `gateway` | Caddy に画面の静的ファイルを足したもの | `127.0.0.1:8080` | なし |
| `books` | `services/books` の Dockerfile | なし | `books-db`、`./backup` |
| `filing` | `services/filing` の Dockerfile | なし | `filing-db`、`etax-schema`、`./backup` |
| `export` | `services/export` の Dockerfile | なし | なし |
| `objectstore` | `versity/versitygw`（版を固定） | なし | `objects` |

- `books` と `filing` のプロセスは、それぞれ 1 つにする。SQLite の書き込みを 1 つのプロセスに集めるため。
- 止めるときは、処理中の要求を 5 秒まで待ってから切る。`docker compose stop` の強制終了（10 秒）より先に、後片付けを済ませるため。
  - 書き込みの途中で切れても、SQLite のトランザクションで、登録の全部が残るか、何も残らないかのどちらかになる。
- `filing` の起動は `books` の起動を待たない。`books` だけの起動もできる。
- `objectstore` には `--fsync` を付ける。
  - 保存の応答を受けた証憑が、電源断で失われないようにするため。

## 入口

`gateway` が、画面と API を同じオリジンで見せる。CORS の設定が要らず、接続の制限も 1 か所で済むため。

| パス | 転送先 |
|---|---|
| `/api/books/` | `books` |
| `/api/filing/` | `filing` |
| `/api/export/` | `export` |
| そのほか | 画面の静的ファイル |

- 開発時は、Vite の開発サーバが同じパスを各サービスに転送する。

## 接続の制限

ログイン機能が無いので、接続元で守る。次の制限は `gateway` で行う。

- `Host` ヘッダが `localhost:8080` か `127.0.0.1:8080` でない要求は拒否する。
  - 外部のサイトが DNS を書き換えて、ブラウザ経由で帳簿を読むことを防ぐため。
- 書き込みの要求で `Origin` ヘッダがあるときは、自分のオリジンと一致しなければ拒否する。
  - 利用者が開いた別のサイトからの書き込みを防ぐため。
- 画面には Content Security Policy を付け、外部への読み込みと送信を禁じる。

サービスの間に認証は置かない。

- `books`、`filing`、`export`、`objectstore` はホストにポートを公開せず、compose のネットワークの中だけで接続できる。
- どのコンテナも同じ利用者の同じマシンにあり、守る相手が増えないため。

## データの置き場

- `books-db`、`filing-db`、`etax-schema`、`objects` は、Docker の名前付きボリュームに置く。
  - SQLite の WAL は共有メモリを使い、Docker Desktop のバインドマウントでは動作が保証されない。
  - versitygw はメタデータを拡張属性に保存する。ホスト側のファイルシステムによっては使えない。
- 各サービスのコンテナには、自分のデータベースのボリュームだけを付ける。
- オブジェクトストレージのバケットは、`books` と `filing` の 2 つに分ける。各サービスは自分のバケットだけを使う。
- `etax-schema` には、[取り込んだスキーマ](../filing/output/etax-schema.md#取得)だけを置く。もう一度取り込めるので、バックアップの対象にしない。
- `./backup` はホストのディレクトリにする。利用者がファイルを出し入れするため。commit の対象から外す。

## 設定と秘密情報

- objectstore のアクセスキーは `.env` に置き、commit しない。
- ログには、金額、取引先、氏名、口座番号、ファイルの中身を出さない。
