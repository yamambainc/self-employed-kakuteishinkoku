import { defineConfig } from '@playwright/test'

/** 起動済みの環境に対して動かす。帳簿が空の状態から始める。 */
export default defineConfig({
  testDir: 'e2e',
  workers: 1,
  retries: 0,
  timeout: 60_000,
  reporter: [['list'], ['html', { open: 'never' }]],
  use: {
    // CI では、実行環境に入っている Chrome を使い、ブラウザの取得を待たない
    ...(process.env.E2E_CHANNEL && { channel: process.env.E2E_CHANNEL }),
    baseURL: process.env.E2E_BASE ?? 'http://127.0.0.1:8080',
    locale: 'ja-JP',
    timezoneId: 'Asia/Tokyo',
    viewport: { width: 1280, height: 900 },
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
})
