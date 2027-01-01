/**
 * PDF の文字を読む worker。
 *
 * pdf.js の画面側と処理側を、どちらもこの中で動かす。時間がかかるときは、worker ごと止められる。
 */
import { isOverLimit } from './memory-limit'
import { getDocument, Util, VerbosityLevel, type PDFPageProxy } from 'pdfjs-dist'
import { WorkerMessageHandler } from 'pdfjs-dist/build/pdf.worker.min.mjs'
import type { TextContent } from 'pdfjs-dist/types/src/display/api'

import { readReceipt, type Found, type Item } from './receipt'

/** 領収書と請求書の額は、初めのほうか終わりにある。長い明細は、初めと終わりだけを読む。 */
const HEAD = 5
const TAIL = 2
/** 1 ページの文字の数の上限。表だけの大きいページを、読み続けない。 */
const MAX_ITEMS = 5000

const NOTHING: Found = { days: [], amounts: [] }

const CMAPS = import.meta.glob<string>('/node_modules/pdfjs-dist/cmaps/*.bcmap', {
  query: '?url&no-inline',
  import: 'default',
  eager: true,
})

/** 埋め込みの無い日本語フォントの、文字コードの表だけを渡す。書体と画像のデータは、文字の読み取りに要らない。 */
class CMapFiles {
  async fetch({ filename }: { filename: string }): Promise<Uint8Array> {
    const url = CMAPS[`/node_modules/pdfjs-dist/cmaps/${filename}`]
    if (!url) throw new Error('not bundled')
    return new Uint8Array(await (await fetch(url)).arrayBuffer())
  }
}

// 別の worker を起こさず、この中で処理させる
Object.assign(globalThis, { pdfjsWorker: { WorkerMessageHandler } })

async function readPages(file: File): Promise<Item[][]> {
  const pdf = await getDocument({
    data: new Uint8Array(await file.arrayBuffer()),
    BinaryDataFactory: CMapFiles,
    useWorkerFetch: false,
    useWasm: false,
    useSystemFonts: false,
    disableFontFace: true,
    verbosity: VerbosityLevel.ERRORS,
  }).promise
  const count = pdf.numPages
  const pages: Item[][] = []
  for (let no = 1; no <= count; no++) {
    if (no > HEAD && no <= count - TAIL) continue
    pages.push(await readPage(await pdf.getPage(no)))
  }
  return pages
}

async function readPage(page: PDFPageProxy): Promise<Item[]> {
  const { transform } = page.getViewport({ scale: 1 })
  const items: Item[] = []
  const reader = page.streamTextContent().getReader() as ReadableStreamDefaultReader<TextContent>
  for (;;) {
    const { done, value } = await reader.read()
    if (done) return items
    for (const item of value.items) {
      if (!('str' in item)) continue
      // 紙の向きに合わせた位置。斜めや縦の文字は読まない
      const [a, b, , , x, y] = Util.transform(transform, item.transform) as number[]
      if (a === undefined || b === undefined || x === undefined || y === undefined) continue
      if (a <= 0 || Math.abs(b) > a * 0.1) continue
      items.push({ text: item.str, x, y, width: item.width, size: item.height || a })
    }
    // 一部だけを読むと、合計を見落とし、ほかの額を 1 つだけの候補にしてしまう
    if (items.length > MAX_ITEMS) throw new Error('too many items')
  }
}

addEventListener('message', (e: MessageEvent<unknown>) => {
  if (!(e.data instanceof File)) return
  void readPages(e.data)
    .then((pages) => (isOverLimit() ? NOTHING : readReceipt(pages)))
    // 壊れたファイルや、パスワードの要るファイル
    .catch(() => NOTHING)
    .then((found) => {
      postMessage({ found })
    })
})
