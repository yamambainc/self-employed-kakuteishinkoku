// 画面の見本を画像にして、docs/design/screens/images に出力する。
import { mkdirSync, readFileSync, rmSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { chromium } from 'playwright'
import { pages } from './pages.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const out = join(here, '../../design/screens/images')
const font = join(here, '../node_modules/@fontsource-variable/noto-sans-jp')
const css = readFileSync(join(font, 'index.css'), 'utf8').replaceAll('./files/', pathToFileURL(join(font, 'files')).href + '/') + readFileSync(join(here, 'mock.css'), 'utf8')
rmSync(out, { recursive: true, force: true })
mkdirSync(out, { recursive: true })
const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1280, height: 400 }, deviceScaleFactor: 1.5 })
await page.goto(pathToFileURL(join(here, 'mock.css')).href)
for (const [name, { cls, html, h }] of Object.entries(pages)) {
  await page.setContent(`<!doctype html><html lang="ja"><style>${css}</style><body class="${cls}" ${h ? `style="--h:${h}px"` : ''}>${html}</body></html>`)
  await page.evaluate(() => document.fonts.ready)
  const over = await page.evaluate(() => [...document.querySelectorAll('main *')].filter((e) => e.scrollWidth > e.clientWidth + 1 && e.clientWidth && getComputedStyle(e).display !== 'inline').map((e) => e.className + ':' + e.textContent.slice(0, 20)))
  if (over.length) console.log(name, over.slice(0, 4))
  await page.locator('body').screenshot({ path: join(out, `${name.replace('_', '-')}.png`) })
}
await browser.close()
