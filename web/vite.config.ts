import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

const books = process.env.BOOKS_UPSTREAM ?? 'http://127.0.0.1:8000'
const filing = process.env.FILING_UPSTREAM ?? 'http://127.0.0.1:8001'
const exporter = process.env.EXPORT_UPSTREAM ?? 'http://127.0.0.1:8002'

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    proxy: { '/api/books': books, '/api/filing': filing, '/api/export': exporter },
  },
  // 手元だけで配信するので、1 つのファイルのままにする
  build: { chunkSizeWarningLimit: 1000 },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.{ts,tsx}'],
    setupFiles: ['./src/test-setup.ts'],
  },
})
