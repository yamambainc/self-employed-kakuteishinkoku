# 技術の選定

使う技術と、選んだ理由です。指定された技術は[要件](../../requirements/README.md)に従います。
版は `uv.lock`、`package-lock.json`、compose ファイルで固定します。

## サーバ

- Python は 3.14 系を使う。
  - [不具合の修正が続く系列](https://devguide.python.org/versions/)のうち、使うライブラリがすべて対応している。
- FastAPI は版を完全に固定する。
  - 1.0 より前の版で、[互換性のない変更がありうる](https://fastapi.tiangolo.com/deployment/versions/)ため。
- パッケージの管理は [uv](https://docs.astral.sh/uv/) のワークスペースを使う。2 つのサービスと共有ライブラリの依存を、1 つのロックファイルで再現できるため。
- `filing` から `books` への接続は HTTPX を使う。
- 型の検査は mypy の strict、書式と静的検査は Ruff を使う。

## SQLite のアクセス層

[SQLAlchemy](https://docs.sqlalchemy.org/en/21/dialects/sqlite.html) 2.1 系と標準の `sqlite3` を、同期で使う。使い方は[データベースの接続](../shared/database.md)に書く。

- 同期にするのは、SQLite の処理がローカルのファイル操作で、並行にする利点が無いため。
- FastAPI のエンドポイントは `def` で書く。スレッドプールで動き、ほかの要求を止めない。
- マイグレーションは [Alembic](https://alembic.sqlalchemy.org/) を使う。SQLAlchemy の定義と実際のスキーマの差を検査できるため。

## オブジェクトストレージ

[versitygw](https://github.com/versity/versitygw) を、POSIX バックエンドで使う。

- オブジェクトが普通のファイルとして残る。コンテナが動かなくても証憑を取り出せる。
- 1 コンテナで動き、クラスタの設定が要らない。
- ライセンスは Apache-2.0。

| 候補 | 採らない理由 |
|---|---|
| MinIO | [リポジトリが保守終了](https://github.com/minio/minio)で、コミュニティ版の配布も無い |
| SeaweedFS | 多数のファイルを分散して持つ構成で、独自の形式で保存する |
| Garage | 複数の拠点への複製が主な用途で、独自の形式で保存する |

クライアントは [boto3](https://pypi.org/project/boto3/) を使う。

- 使う操作は `PutObject`、`GetObject`、`HeadObject`、`ListObjectsV2`、`CreateBucket` に限る。
  - 別の S3 互換コンテナへ替えるときに、サービスを直さずに済ませるため。

## 帳簿と申告の書類

帳簿と申告の控えの PDF は、[ReportLab](https://pypi.org/project/reportlab/) で描く。

- 日本語の TrueType フォントを、使った文字だけ埋め込める。長い表の改ページも扱える。
- BSD ライセンスで、公開リポジトリのコードに条件が付かない。
- HTML から作る方式は採らない。イメージにブラウザを入れることになるため。
- フォントは BIZ UDGothic（SIL Open Font License）を同梱する。

`.xtx` は [lxml](https://pypi.org/project/lxml/) で作り、国税庁の XML スキーマで検証する。標準の XML モジュールには、スキーマの検証が無いため。

国税庁の CAB ファイルは、[cabextract](https://www.cabextract.org.uk/) で展開する。日本語のファイル名を、文字コードを指定して読めるため。

## 入口

[Caddy](https://caddyserver.com/) を使う。

- 静的ファイルの配信、パスでの転送、`Host` と `Origin` の検査を、1 つの設定ファイルで書ける。
- 画面を片方のサービスから配信すると、そのサービスが止まったときに、もう片方の画面も使えなくなる。

## 画面

- TypeScript は 5.9 系を使う。API の型を作る openapi-typescript が 5 系だけに対応するため。
- 画面遷移は React Router、サーバの状態の取得は TanStack Query を使う。
- グラフは、資産推移の折れ線の 1 種類だけなので、ライブラリを使わずに SVG で描く。
- 各サービスの FastAPI が出す OpenAPI の定義から、openapi-typescript で API の型を生成する。
  - サーバと画面で型を二重に書かないため。
  - 生成した型は commit し、定義との差を CI で検査する。

## PDF の文字の読み取り

登録する証憑の PDF は、[PDF.js](https://mozilla.github.io/pdf.js/) で、ブラウザの中で読む。

- ファイルを、利用者のブラウザの外に出さずに済む。
- Worker の中で動かし、時間がかかるときは Worker ごと止められる。サービスのメモリと時間も使わない。
- フォントを埋め込んでいない日本語の PDF も、文字コードの表で読める。表は画面のファイルと一緒に配信する。
- ライセンスは Apache-2.0。
- 1 つのファイルで確保するメモリに、合計 256 MB の上限を付ける。数十 KB でも、展開すると数 GB になる PDF があり、ブラウザが画面ごと止めるため。

| 候補 | 採らない理由 |
|---|---|
| pypdf | サービスで読むことになり、登録の前にファイルを送る操作と、時間とメモリの上限を付けた別のプロセスが要る |
