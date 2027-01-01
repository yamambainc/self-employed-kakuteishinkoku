import type { Found } from './receipt'

/** これより長くかかるファイルは、読み取れなかったとみなす。 */
const TIME_LIMIT = 10_000
/** 登録できる大きさの上限。これより大きいファイルは、どのみち登録できない。 */
const MAX_SIZE = 20 * 1024 * 1024
const NOTHING: Found = { days: [], amounts: [] }

export const isPdf = (file: File) => file.type === 'application/pdf' || /\.pdf$/i.test(file.name)

/**
 * PDF の文字から、取引日と金額の候補を読む。ファイルは、ブラウザの外に出さない。
 *
 * 読めないときは、候補の無い結果を返す。やめるときは signal で知らせる。
 */
export function readPdf(file: File, signal: AbortSignal): Promise<Found> {
  if (file.size > MAX_SIZE) return Promise.resolve(NOTHING)
  return new Promise((resolve) => {
    const worker = new Worker(new URL('./receipt.worker.ts', import.meta.url), { type: 'module' })
    const finish = (found: Found) => {
      clearTimeout(timer)
      worker.terminate()
      resolve(found)
    }
    const stop = () => finish(NOTHING)
    const timer = setTimeout(stop, TIME_LIMIT)
    signal.addEventListener('abort', stop, { once: true })
    worker.addEventListener('error', stop)
    // pdf.js も、同じ worker から知らせを送る
    worker.addEventListener('message', (e: MessageEvent<{ found?: Found }>) => {
      if (e.data.found) finish(e.data.found)
    })
    worker.postMessage(file)
  })
}
