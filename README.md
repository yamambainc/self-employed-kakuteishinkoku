# self-employed-kakuteishinkoku

個人事業主が、取引データから複式簿記の帳簿を作り、確定申告の書類を用意するためのツールです。手元の Docker だけで動きます。

- [設計資料](docs/README.md)
- 設計資料を HTML で読むには、`docs/site` で `npm install` と `npm run build` を実行し、`dist/index.html` を開く。
- 画面の見本を直すには、`docs/site/mock/pages.mjs` を編集し、`docs/site` で `npx playwright install chromium` と `npm run mock` を実行する。

取引のデータ、証憑、データベースは commit しない。
