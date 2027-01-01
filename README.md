# self-employed-kakuteishinkoku

個人事業主が、取引データから複式簿記の帳簿を作り、確定申告の書類を用意するためのツールです。手元の Docker だけで動きます。

- [設計資料](docs/README.md)
- 設計資料を HTML で読むには、`docs/site` で `npm install` と `npm run build` を実行し、`dist/index.html` を開く。

取引のデータ、証憑、データベースは commit しない。

## 使い始める

Docker と Docker Compose が要ります。Linux、macOS、Windows の WSL の端末で実行します。

```sh
git clone https://github.com/yamambainc/self-employed-kakuteishinkoku.git
cd self-employed-kakuteishinkoku
./setup.sh
docker compose up --build -d
```

起動したら、ブラウザで <http://localhost:8080> を開きます。初回は、イメージの作成に時間がかかります。

`./setup.sh` は、設定ファイル `.env` を作ります。中身は次の 2 つです。

- `S3_ACCESS_KEY` と `S3_SECRET_KEY`：証憑の保管場所に接続するための、乱数の鍵。手元の Docker の中だけで使い、AWS とは関係しない
- `APP_UID` と `APP_GID`：`./backup` に書き込む利用者の番号

## 使う順番

ホームに、残っている作業と、次に開く画面が出ます。

1. **年分を作る**：消費税の質問に答えると、免税か課税かと、使える特例が決まる
2. **期首残高を入れる**：「年分の決算」の「期首残高」に、1 月 1 日時点の残高を入れる。その年に開いた口座は 0 円とする。開業した年は、残高が無ければ省ける
3. **明細を取り込む**：「取込」で、GMO あおぞらネット銀行の次の 3 つの形式を読める
   - 入出金明細の通常の CSV と、全銀協形式の CSV。両方を取り込んでも、同じ明細は増えない
   - デビットカードの利用明細。口座の入出金明細の後に取り込むと、支払いに自動で結び付く
   - ほかの銀行の明細は、[読み取り方を足す](services/books/src/books/adapters/README.md)と取り込める。クレジットカードの明細は、まだ足せない
4. **請求を登録する**：後から入金される売上は、「売掛金」に請求を登録し、入金と消し込む。源泉徴収された額も、ここで記録する
5. **仕訳する**：「取引の仕訳」で科目を決める。同じ相手の取引は、「まとめて仕訳」で一度に決められる。長く使う高額な物は、「固定資産」に登録する。領収書のファイルは、「証憑」で登録しながら仕訳に結び付ける。文字の入った PDF なら、取引日と金額の候補から選べる
6. **決算を締める**：年が明けたら、「年分の決算」で、設定、決算の仕訳、内訳、締めの順に進める。証憑の無い経費は、締めるまでに、ファイルを付けるか、紙で保管しているか、領収書が無いかを決める
7. **申告の書類を作る**：上の「申告」に切り替え、決算の取込、設定、申告情報、計算の確認、確定の順に進める。確定した後に、控えの PDF と `.xtx` を出せる

3 から 5 は、年末まで繰り返します。`.xtx` には、下の「e-Tax のスキーマの取込」が要ります。

## 日々の操作

| 目的 | コマンド |
|---|---|
| 起動 | `docker compose up -d` |
| 停止 | `docker compose down` |
| 状態の確認 | `docker compose ps` |
| ログの確認 | `docker compose logs -f` |
| 新しい版への更新 | `git pull`、`docker compose up --build -d` |
| バックアップの一覧 | `./restore.sh` |
| バックアップから戻す | `./restore.sh <バックアップの名前>`。片方だけなら、後ろに `books`（決算）か `filing`（申告）を付ける |
| ダウンロードした ZIP から戻す | `./restore.sh <ZIP>` |
| ダウンロードした ZIP が壊れていないか確かめる | `./restore.sh --check <ZIP>` |
| e-Tax のスキーマの取込 | `docker compose run --rm filing python -m filing.schemas install` |

- 帳簿と証憑は Docker のボリュームにあり、停止や更新では消えない。`docker compose down -v` だけは、すべて消す。
- バックアップは画面の「バックアップ」で取り、`./backup` に置かれる。更新の前に取っておく。決算を締めたときと、申告を確定したときは、そのサービスの分を自動で取る。どちらも、起動していれば月に 1 回も自動で取る。失敗すると、画面の上に出る。証憑のファイルが壊れていれば、それだけを除いて取り、直し方を画面の上に出す。
- 画面の「バックアップ」の「ZIP をダウンロード」で、領収書、請求書、帳簿、申告書の控え、データベースを、フォルダに分けた 1 つの ZIP にできる。ZIP は暗号化されないので、保管場所に注意し、このパソコンとは別の場所に置く。
- 決算と申告は、別々に戻せる。片方が古くなって合わなくなったときは、申告の画面の「1 決算」に、照合の結果と直し方が出る。
- e-Tax のスキーマは、e-Tax ソフトに組み込むファイル（`.xtx`）を作るときだけ要る。国税庁のサイトから約 126 MB をダウンロードする。1 回だけ実行すればよい。
- 決算だけを使うときは、`docker compose up -d gateway books` で起動できる。

### 新しいパソコンに移す、壊れたパソコンから戻す

ダウンロードした ZIP が 1 つあれば、帳簿、申告、証憑を戻せます。新しいパソコンで、次を実行します。

```sh
git clone https://github.com/yamambainc/self-employed-kakuteishinkoku.git
cd self-employed-kakuteishinkoku
./setup.sh
./restore.sh <ZIP のパス>
docker compose up --build -d
```

`.xtx` を作るときは、「e-Tax のスキーマの取込」をもう一度実行します。

## 開発

[uv](https://docs.astral.sh/uv/) と Node.js 22 以上が要ります。

| 目的 | コマンド |
|---|---|
| 依存の取得 | `uv sync`、`npm --prefix web ci` |
| サーバの検査 | `uv run ruff check`、`uv run ruff format --check`、`uv run mypy`、`uv run pytest -n auto` |
| 画面の検査 | `npm --prefix web run lint`、`npm --prefix web run typecheck`、`npm --prefix web test` |
| 画面からの一連の操作 | 帳簿が空の環境を起動して、`npm --prefix web run e2e -- books.spec.ts`。1 年分は、空の環境で `closing.spec.ts`、`filing.spec.ts` の順に実行する。`tax.spec.ts`（課税事業者の年分）と `first-use.spec.ts`（初めて使う人が間違えやすい所）も、それぞれ空の環境で実行する |
| API の型の作り直し | `scripts/generate-api.sh` |
| ZIP の展開の確認 | ZIP を作るコードを変えたら、`uv run python scripts/sample_zip.py make sample.zip 4400` で 4 GB を超える架空の ZIP を作り、Windows か macOS で展開して、`sample_zip.py check sample.zip <展開した場所>` で名前と内容を比べる |
| CI に入れていない長い検査 | `scripts/check-full.sh`。約 15 分かかる。復元、マイグレーション、API の入出力を変えたときに、ツールを止めてから実行する。今の帳簿には触らない |

- 取り込める明細の形式を増やすには、[明細の形式の足し方](services/books/src/books/adapters/README.md)に従う。
- API の入出力を変えたら、型を作り直して一緒に commit する。CI が差を検査する。
- 国税庁のスキーマを使うテストは、環境変数 `ETAX_SCHEMA_DIR` に、[取り込んだ場所](docs/design/filing/output/etax-schema.md#取得)のパスを入れると動く。CI では動かさない。
- オブジェクトストレージを使うテストは、環境変数 `VERSITYGW` に [versitygw](https://github.com/versity/versitygw/releases) の実行ファイルのパスを入れると動く。

置き場所の分け方は[リポジトリの構成](docs/design/system/README.md#リポジトリの構成)に書かれています。
