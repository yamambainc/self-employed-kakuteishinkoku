# self-employed-kakuteishinkoku

個人事業主が、取引データから複式簿記の帳簿を作り、確定申告の書類を用意するためのツールです。手元の Docker だけで動きます。

- [設計資料](docs/README.md)
- 設計資料を HTML で読むには、`docs/site` で `npm install` と `npm run build` を実行し、`dist/index.html` を開く。

取引のデータ、証憑、データベースは commit しない。

## 使い始める

Docker と Docker Compose が要ります。

1. `.env.example` を `.env` に写し、`S3_ACCESS_KEY` と `S3_SECRET_KEY` に、自分で決めた長い文字列を入れる
2. `docker compose up --build -d` を実行する
3. ブラウザで <http://localhost:8080> を開く

- 止めるときは `docker compose down` を実行する。帳簿と証憑は Docker のボリュームに残る。
- `docker compose down -v` は、帳簿と証憑も消す。
- バックアップは `./backup` に置かれる。戻すときは `./restore.sh <バックアップの名前>` を実行する。名前を省くと、一覧を示す。
- e-Tax ソフトに組み込むファイル（`.xtx`）を作るときは、国税庁の公開しているスキーマを取り込む。`docker compose run --rm filing python -m filing.schemas install` を 1 回実行する。
- 決算だけを使うときは、`docker compose up -d gateway books` で起動できる。

## 開発

[uv](https://docs.astral.sh/uv/) と Node.js 22 以上が要ります。

| 目的 | コマンド |
|---|---|
| 依存の取得 | `uv sync`、`npm --prefix web ci` |
| サーバの検査 | `uv run ruff check`、`uv run ruff format --check`、`uv run mypy`、`uv run pytest` |
| 画面の検査 | `npm --prefix web run lint`、`npm --prefix web run typecheck`、`npm --prefix web test` |
| 画面からの一連の操作 | 帳簿が空の環境を起動して、`npm --prefix web run e2e -- books.spec.ts`。1 年分は、空の環境で `closing.spec.ts`、`filing.spec.ts` の順に実行する |
| API の型の作り直し | `scripts/generate-api.sh` |

- API の入出力を変えたら、型を作り直して一緒に commit する。CI が差を検査する。
- 国税庁のスキーマを使うテストは、環境変数 `ETAX_SCHEMA_DIR` に、[取り込んだ場所](docs/design/filing/output/etax-schema.md#取得)のパスを入れると動く。CI では動かさない。
- オブジェクトストレージを使うテストは、環境変数 `VERSITYGW` に [versitygw](https://github.com/versity/versitygw/releases) の実行ファイルのパスを入れると動く。

置き場所の分け方は[リポジトリの構成](docs/design/system/README.md#リポジトリの構成)に書かれています。
