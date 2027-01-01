/** PDF の文字から、取引日と金額の候補を読み取る。 */

/** 1 ページの中の、ひと続きの文字。y は下に向かって増える。 */
export interface Item {
  text: string
  x: number
  y: number
  width: number
  /** 文字の高さ */
  size: number
}

/** 候補。1 つなら、その値とみなせる。2 つ以上なら、どれかを決められない。 */
export interface Found {
  days: string[]
  amounts: number[]
}

interface Cell extends Item {
  /** 左から順に並ぶ値。label は、値の直前の文字 */
  values: { day?: string; amount?: number; isMarked: boolean; label: string; after: string }[]
}

/** これより候補が多ければ、読み取れなかったとみなす。 */
const MAX_CHOICES = 3

const DATE =
  /(?:(20\d\d)|(令和|平成|R|H)\s*(\d{1,2}|元))\s*([年/.-])\s*(\d{1,2})\s*[月/.-]\s*(\d{1,2})(?!\d)/g
const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']
/** 「July 5, 2026」 */
const ENGLISH_DATE = /\b([a-z]{3})[a-z]*\.? (\d{1,2}), (20\d\d)(?!\d)/gi
/** フォントに文字の情報が無く、読めない文字 */
const UNREADABLE = /[\0\uFFFD\uE000-\uF8FF]/
// 円記号は、文字コードによって \ になる
const AMOUNT = /([¥\\]\s*)?(\d{1,3}(?:,\d{3})+|\d+)(\s*円)?/g
const RANGE = /^\s*日?\s*(?:\([^)]*\))?\s*(?:[~〜–—-]|から)/

const DATE_LABEL =
  /発行日|発行年月日|領収日|領収年月日|取引日|取引年月日|利用日|購入日|注文日|支払日|支払い日|決済日|請求日|作成日|日付|日時|買上日|date/i
const OTHER_DATE = /期限|期日|予定|有効|登録|開始|終了|期間|次回|更新|締|納入|due/i

const WITH_TAX = /税込/
const TOTAL =
  /合計|総額|総計|領収金?額|請求金?額|支払い?金?額|支払い?合計|利用金?額|決済金?額|total|amount(?:paid|due)/i
const PLAIN = /^(?:金額|但し?)|上記正に領収/
const OTHER_AMOUNT =
  /小計|税抜|税別|消費税|税額|内税|外税|対象|内訳|単価|ポイント|割引|値引|釣|預|残高|前回|繰越|手数料|送料|源泉|subtotal|tax|discount/i

/** ページごとの文字から読み取る。 */
export function readReceipt(pages: Item[][]): Found {
  const days: { value: string; rank: number }[] = []
  const amounts: { value: number; rank: number }[] = []
  for (const page of pages) {
    const rows = toRows(page)
    rows.forEach((row, no) => {
      row.forEach((cell, column) => {
        cell.values.forEach((v, index) => {
          const near = labels(rows, no, column, index)
          if (v.day !== undefined) {
            const rank = dayRank(near)
            if (rank !== null && !RANGE.test(v.after)) days.push({ value: v.day, rank })
          } else if (v.amount !== undefined) {
            const rank = amountRank(near, v.after)
            // 印の無い数は、合計などの見出しがあるときだけ、金額とみなす
            if (rank !== null && (v.isMarked || rank < UNLABELED))
              amounts.push({ value: v.amount, rank })
          }
        })
      })
    })
  }
  return { days: best(days), amounts: best(amounts) }
}

const UNLABELED = 9

/** 見出しのいちばん確かなものだけを残す。 */
function best<T>(found: { value: T; rank: number }[]): T[] {
  const top = Math.min(...found.map((f) => f.rank))
  const values = [...new Set(found.filter((f) => f.rank === top).map((f) => f.value))]
  return values.length <= MAX_CHOICES ? values : []
}

/** 近い順の見出しで決める。ほかの意味の日付は null。 */
function dayRank(near: string[]): number | null {
  for (const label of near) {
    if (UNREADABLE.test(label) || OTHER_DATE.test(label)) return null
    if (DATE_LABEL.test(label)) return 0
  }
  return UNLABELED
}

function amountRank(near: string[], after: string): number | null {
  const isWithTax = /^\s*\(?税込/.test(after)
  if (/^\s*\(?税[抜別]/.test(after)) return null
  for (const label of near) {
    if (UNREADABLE.test(label) || OTHER_AMOUNT.test(label)) return null
    if (TOTAL.test(label)) return isWithTax || WITH_TAX.test(label) ? 0 : 1
    if (WITH_TAX.test(label) || PLAIN.test(label)) return 2
  }
  return UNLABELED
}

/** 値の見出しになりうる文字。同じ行の左の近いものから順に並べ、無ければ、すぐ上の行を見る。 */
function labels(rows: Cell[][], no: number, column: number, index: number): string[] {
  const row = rows[no] ?? []
  const cell = row[column]
  const value = cell?.values[index]
  if (!cell || !value) return []
  const found = [value.label]
  if (index === 0) {
    // 左の値より左にある文字は、その値の見出しとみなす
    for (let i = column - 1; i >= 0; i--) {
      const left = row[i]
      if (!left) break
      const last = left.values.at(-1)
      found.push(last ? last.after : left.text)
      if (last) break
    }
  }
  const texts = found.map(squeeze).filter((t) => /[^\d\W]|[^\x20-\x7e]/.test(t))
  if (texts.length > 0) return texts
  const above = rows[no - 1] ?? []
  // 値のある行の見出しは、その行の値のもの
  if (above.some((c) => c.values.length > 0)) return []
  const overlap = (c: Cell) =>
    Math.min(c.x + c.width, cell.x + cell.width) - Math.max(c.x, cell.x) + cell.size
  const header = above
    .filter((c) => cell.y - c.y < cell.size * 4 && overlap(c) > 0)
    .toSorted((a, b) => overlap(b) - overlap(a))[0]
  return header ? [squeeze(header.text)] : []
}

const squeeze = (text: string) => text.replace(/\s/g, '').replace(/消費税等?込み?/g, '税込')

/** 高さのそろう文字を行にし、離れた文字を別のセルに分ける。 */
function toRows(items: Item[]): Cell[][] {
  const rows: Item[][] = []
  for (const item of items.filter((i) => i.text.trim()).toSorted((a, b) => a.y - b.y)) {
    const row = rows.at(-1)
    const first = row?.[0]
    if (row && first && item.y - first.y < Math.min(first.size, item.size) * 0.6) row.push(item)
    else rows.push([item])
  }
  return rows.map((row) => {
    const cells: Item[] = []
    for (const item of row.toSorted((a, b) => a.x - b.x)) {
      const last = cells.at(-1)
      const gap = last ? item.x - last.x - last.width : 0
      // 「合　計」のように、1 字ずつ離した見出しもつなぐ
      const isSpaced = last && /(?:^|\s)[^\x20-\x7e]$/.test(last.text) && item.text.length === 1
      if (last && gap < item.size * (isSpaced ? 4 : 1)) {
        last.text += (gap > item.size * 0.15 ? ' ' : '') + item.text
        last.width = item.x + item.width - last.x
      } else cells.push({ ...item })
    }
    return cells.map((c) => {
      const text = c.text.normalize('NFKC')
      return { ...c, text, values: valuesIn(text) }
    })
  })
}

function valuesIn(text: string): Cell['values'] {
  const found: { start: number; end: number; day?: string; amount?: number; isMarked: boolean }[] =
    []
  const addDay = (start: number, all: string, day: string | null) => {
    if (day && !/[\dA-Za-z-]$/.test(text.slice(0, start)))
      found.push({ start, end: start + all.length, day, isMarked: true })
  }
  for (const m of text.matchAll(DATE)) {
    const [all, west, era, no, , month, date] = m
    const start = /平成|H/.test(era ?? '') ? 1988 : 2018
    const year = west ? Number(west) : start + (no === '元' ? 1 : Number(no))
    addDay(m.index, all, toDay(year, Number(month), Number(date)))
  }
  for (const m of text.matchAll(ENGLISH_DATE)) {
    const month = MONTHS.indexOf((m[1] ?? '').toLowerCase()) + 1
    addDay(m.index, m[0], toDay(Number(m[3]), month, Number(m[2])))
  }
  // 日付の数を、金額として読まない
  const blank = (all: string) => ' '.repeat(all.length)
  const rest = text.replace(DATE, blank).replace(ENGLISH_DATE, blank)
  for (const m of rest.matchAll(AMOUNT)) {
    const [start, end] = [m.index, m.index + m[0].length]
    const isMarked = m[1] !== undefined || m[3] !== undefined
    const digits = m[2] ?? ''
    const [before, after] = [rest.slice(0, start), rest.slice(end)]
    // 負の額、電話番号、数量、率、途中で切れた数を除く
    if (/[-−△▲\dA-Za-z,./:]$/.test(before) || /\d\s$/.test(before)) continue
    if (/^(?:[\d,.:/%A-Za-z]|-\d|\s\d)/.test(after)) continue
    if (!isMarked && (digits.length < 3 || /^\s*[年月日時分個点件枚本回名人台式月号]/.test(after)))
      continue
    const amount = Number(digits.replaceAll(',', ''))
    if (amount > 0 && amount < 1e13) found.push({ start, end, amount, isMarked })
  }
  found.sort((a, b) => a.start - b.start)
  return found.map((f, i) => ({
    ...f,
    label: text.slice(found[i - 1]?.end ?? 0, f.start),
    after: text.slice(f.end, found[i + 1]?.start),
  }))
}

/** 実際にある日だけを返す。 */
function toDay(year: number, month: number, day: number): string | null {
  const date = new Date(Date.UTC(year, month - 1, day))
  if (date.getUTCMonth() !== month - 1 || date.getUTCDate() !== day) return null
  return date.toISOString().slice(0, 10)
}
