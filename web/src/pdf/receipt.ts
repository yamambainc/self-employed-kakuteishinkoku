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

export interface Candidates<T> {
  values: T[]
  /** 値が 1 つで、確かめずに欄へ入れてよいか。そうでなければ、利用者が選ぶ */
  isSure: boolean
}

export interface Found {
  days: Candidates<string>
  amounts: Candidates<number>
}

export const NOTHING: Found = {
  days: { values: [], isSure: false },
  amounts: { values: [], isSure: false },
}

interface Value {
  day?: string
  amount?: number
  /** 円の印が付いているか */
  isMarked: boolean
  /** 3 桁ごとの区切りがあるか */
  isGrouped?: boolean
  /** 同じセルの、前の値との間の文字 */
  label: string
  /** 同じセルの、次の値までの文字 */
  after: string
  x: number
  width: number
}

interface Cell extends Item {
  /** 左から順に並ぶ値 */
  values: Value[]
}

/** これより候補が多ければ、読み取れなかったとみなす。 */
const MAX_CHOICES = 3

const DATE =
  /(?:(20\d\d)|(令和|平成|R|H)\s*(\d{1,2}|元))\s*([年/.-])\s*(\d{1,2})\s*[月/.-]\s*(\d{1,2})(?!\d)(?:\s*日)?/g
const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']
/** 「July 5, 2026」 */
const ENGLISH_DATE = /\b([a-z]{3})[a-z]*\.? (\d{1,2}), (20\d\d)(?!\d)/gi
/** フォントに文字の情報が無く、読めない文字 */
const UNREADABLE = /[\0\uFFFD\uE000-\uF8FF]/
// 円記号は、文字コードによって \ になる
const AMOUNT = /([¥\\]\s*)?(\d{1,3}(?:,\d{3})+|\d+)(\s*円)?/g

/** 期間の途中と終わりをつなぐ文字 */
const TO = '[~〜–—-]|から'
const STARTS_RANGE = new RegExp(`^(?:${TO})`)
const ENDS_RANGE = new RegExp(`(?:${TO})$`)
/** 「2026年7月31日までに」など、日付の後に付く文字で分かる、取引日でないもの */
const NOT_DAY_AFTER = /^(?:まで|迄|以降|以後|以内|より|締|付?分|期限|必着|現在|設立|施行|納品|検収)/
const DAY_AFTER = /^(?:付?発行|領収|付$)/

const DATE_LABEL =
  /発行日|発行年月日|領収日|領収年月日|取引日|取引年月日|利用日|購入日|注文日|決済日|請求日|作成日|日付|日時|買上日|date|issued|paidon/i
/** 請求書では、先の日付のことがある */
const PAY_DATE = /支払い?日|振込み?日|引き?落と?し?日|振替日/
const OTHER_DATE =
  /期限|期日|予定|有効|登録|開始|終了|期間|次の|次回|次期|更新|締|納入|納品|検収|設立|創業|創立|施行|制定|改[定正訂]|生年|誕生|製造|賞味|消費期|印刷|出力|契約|due|next|renew|expir|valid|period|until|birth|print/i
/** 書類の名前。この後の日付は、見出しの無い日付と同じに扱う */
const TITLE = /領収|請求書|レシート|receipt|invoice/i

const WITH_TAX = /税込/
const TOTAL =
  /合計|総額|総計|会計|領収金?額|請求金?額|支払い?金?額|利用金?額|決済金?額|(?:^|[^小累])計$|total|amount(?:paid|due)/i
const PLAIN = /^(?:金額|但し?)|上記正に領収/
const OTHER_AMOUNT =
  /小計|累計|税抜|税別|消費税|税額|内税|外税|対象|内訳|単価|ポイント|割引|値引|釣|預|残高|前回|繰越|手数料|送料|源泉|返金|可能|年間|保有|点数|数量|個数|件数|番号|コード|%|subtotal|tax|discount|points?$/i
const FOREIGN = /[$€£]\s*\d|\d\s*[$€£]|\b(?:USD|EUR|GBP|CNY|KRW|TWD|AUD|SGD|HKD)\b/

/** 見出しの確かさ。小さいほど確か */
const LABELED = 0
const WEAK = 2
const UNLABELED = 9

interface Read<T> {
  value: T
  rank: number
  /** ほかに候補が無くても、利用者が選ぶか */
  isUnsure: boolean
}

/** ページごとの文字から読み取る。決められないときは、候補を並べるか、何も返さない。 */
export function readReceipt(pages: Item[][]): Found {
  const days: Read<string>[] = []
  const amounts: Read<number>[] = []
  let hasOthers = false
  const tables = pages.map(toRows)
  for (const rows of tables) {
    rows.forEach((row, no) => {
      row.forEach((cell, column) => {
        cell.values.forEach((v, index) => {
          const at: Place = { rows, no, column, index }
          if (v.day !== undefined) {
            const read = readDay(at, v)
            if (read) days.push({ value: v.day, ...read })
          } else if (v.amount !== undefined) {
            const read = readAmount(at, v)
            if (read) amounts.push({ value: v.amount, ...read })
            else if (v.isMarked || v.isGrouped) hasOthers = true
          }
        })
      })
    })
  }
  const isForeign = tables.some((rows) => rows.some((r) => r.some((c) => FOREIGN.test(c.text))))
  return {
    days: best(days),
    // 外貨の書類では、円の額が参考の額や税のことがある
    amounts: isForeign
      ? NOTHING.amounts
      : best(
          // ほかの意味の額もある書類では、見出しの無い額が合計とは限らない
          amounts.map((a) => ({ ...a, isUnsure: a.isUnsure || (a.rank > LABELED && hasOthers) })),
        ),
  }
}

/** 見出しのいちばん確かなものだけを残す。 */
function best<T>(found: Read<T>[]): Candidates<T> {
  const top = Math.min(...found.map((f) => f.rank))
  const left = found.filter((f) => f.rank === top)
  const values = [...new Set(left.map((f) => f.value))]
  return {
    values: values.length <= MAX_CHOICES ? values : [],
    isSure: values.length === 1 && left.some((f) => !f.isUnsure),
  }
}

interface Place {
  rows: Cell[][]
  no: number
  column: number
  index: number
}

/** ほかの意味の日付なら null。 */
function readDay(at: Place, v: Value): Omit<Read<string>, 'value'> | null {
  const after = squeeze(v.after.trim() || textAfter(at)).replace(/^\([^)]*\)/, '')
  const near = labelsOf(at)
  const before = textBefore(at)
  if (STARTS_RANGE.test(after) || ENDS_RANGE.test(before) || NOT_DAY_AFTER.test(after)) return null
  if (DAY_AFTER.test(after)) return { rank: LABELED, isUnsure: false }
  const labels = near.length > 0 ? near : headerOf(at, v).labels
  for (const label of labels) {
    if (UNREADABLE.test(label) || OTHER_DATE.test(label)) return null
    if (PAY_DATE.test(label)) return { rank: LABELED, isUnsure: true }
    if (DATE_LABEL.test(label)) return { rank: LABELED, isUnsure: false }
  }
  // 意味の分からない見出しが付いた日付は、利用者が選ぶ。上の行の文字は、日付の見出しのときだけ数える
  const unknown = near.length > 0 ? near : labels.filter((t) => t.includes('日'))
  return { rank: UNLABELED, isUnsure: !unknown.every((t) => TITLE.test(t)) }
}

/** 合計などの額でなければ null。 */
function readAmount(at: Place, v: Value): Omit<Read<number>, 'value'> | null {
  const after = squeeze(v.after)
  if (/^\(?税[抜別]/.test(after)) return null
  const own = labelsOf(at)
  const shared = own.length > 0 ? own : labelsOfRow(at)
  const rank = amountRank(shared)
  if (rank === null) return null
  const row = at.rows[at.no] ?? []
  const isTable = row.flatMap((c) => c.values).filter((x) => x.amount !== undefined).length > 1
  const header = headerOf(at, v)
  const headerRank = amountRank(header.labels)
  if (rank === LABELED) {
    // 列の多い合計の行では、税抜や消費税の列を除く
    return isTable && headerRank === null ? null : { rank, isUnsure: false }
  }
  if (headerRank === null) return null
  if (headerRank < UNLABELED) {
    // 明細の列の額は、合計ではない
    const isItem = header.count > 1 || (headerRank > LABELED && shared.length > 0)
    return isItem ? null : { rank: headerRank, isUnsure: false }
  }
  if (rank === WEAK || WITH_TAX.test(after.slice(0, 4))) return { rank: WEAK, isUnsure: false }
  // 印の無い数は、合計などの見出しがあるときだけ、金額とみなす
  if (!v.isMarked) return null
  const unknown = [...shared, ...header.labels]
  return { rank: UNLABELED, isUnsure: !unknown.every((t) => TITLE.test(t)) }
}

/** 近い順の見出しで決める。ほかの意味の額は null。 */
function amountRank(labels: string[]): number | null {
  for (const label of labels) {
    if (UNREADABLE.test(label) || OTHER_AMOUNT.test(label)) return null
    if (TOTAL.test(label)) return LABELED
    if (WITH_TAX.test(label) || PLAIN.test(label)) return WEAK
  }
  return UNLABELED
}

/** 同じ行の、左の値との間にある文字。近い順に並べる。 */
function labelsOf({ rows, no, column, index }: Place): string[] {
  const row = rows[no] ?? []
  const found = [row[column]?.values[index]?.label ?? '']
  for (let i = column - 1; index === 0 && i >= 0; i--) {
    const last = row[i]?.values.at(-1)
    found.push(last ? last.after : (row[i]?.text ?? ''))
    if (last) break
  }
  return meaningful(found)
}

/** 「合計 1,000 100 1,100」のように、左の値と見出しを共有するときの、行の見出し。 */
function labelsOfRow({ rows, no, column, index }: Place): string[] {
  const row = rows[no] ?? []
  const left = row
    .slice(0, column + 1)
    .flatMap((cell, i) =>
      cell.values.length === 0
        ? [cell.text]
        : cell.values.slice(0, i === column ? index : undefined).map((v) => v.label),
    )
  return meaningful(left.toReversed())
}

const meaningful = (texts: string[]) =>
  texts.map(squeeze).filter((t) => /[A-Za-z%]|[^\x20-\x7e]/.test(t))

/** 期間の終わりの前の文字。行の初めの値なら、上の行の終わりを見る。 */
function textBefore({ rows, no, column, index }: Place): string {
  const cell = rows[no]?.[column]
  const label = cell?.values[index]?.label ?? ''
  if (label.trim() || index > 0) return squeeze(label)
  const left = column > 0 ? rows[no]?.[column - 1] : rows[no - 1]?.at(-1)
  return squeeze(left?.text ?? '')
}

function textAfter({ rows, no, column }: Place): string {
  return rows[no]?.[column + 1]?.text ?? ''
}

/** 表の列の見出しと、その下に並ぶ値の数。 */
function headerOf({ rows, no }: Place, v: Value): { labels: string[]; count: number } {
  const overlap = (c: { x: number; width: number }, size: number) =>
    Math.min(c.x + c.width, v.x + v.width) - Math.max(c.x, v.x) + size
  const isNear = (upper: number, lower: number) => {
    const [a, b] = [rows[upper]?.[0], rows[lower]?.[0]]
    return a !== undefined && b !== undefined && b.y - a.y < Math.max(a.size, b.size) * 4
  }
  /** 同じ列で、合計などの見出しを持たない額 */
  const isItem = (i: number) =>
    (rows[i] ?? []).some((cell, column) =>
      cell.values.some(
        (x, index) =>
          x.amount !== undefined &&
          overlap(x, 0) > 0 &&
          amountRank(labelsOfRow({ rows, no: i, column, index })) === UNLABELED,
      ),
    )
  for (let i = no - 1; i >= 0 && isNear(i, i + 1); i--) {
    const row = rows[i] ?? []
    if (row.some((c) => c.values.length > 0)) continue
    const cell = row
      .filter((c) => overlap(c, c.size) > 0)
      .toSorted((a, b) => overlap(b, b.size) - overlap(a, a.size))[0]
    // 長い品名の続きなど、ほかの列だけの行は飛ばす
    if (!cell) continue
    // 値のすぐ上でなければ、表の見出しの行だけを使う
    if (i < no - 1 && row.length < 2) return { labels: [], count: 0 }
    let count = 0
    for (let k = i + 1; k < rows.length && isNear(k - 1, k); k++) if (isItem(k)) count++
    return { labels: meaningful([cell.text]), count }
  }
  return { labels: [], count: 0 }
}

const squeeze = (text: string) =>
  text.replace(/\s/g, '').replace(/消費税等?(?:\(?\d+%\)?)?込み?/g, '税込')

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
      return { ...c, text, values: valuesIn(text, c) }
    })
  })
}

function valuesIn(text: string, cell: Item): Value[] {
  const found: {
    start: number
    end: number
    day?: string
    amount?: number
    isMarked: boolean
    isGrouped?: boolean
  }[] = []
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
    if (amount > 0 && amount < 1e13)
      found.push({ start, end, amount, isMarked, isGrouped: digits.includes(',') })
  }
  found.sort((a, b) => a.start - b.start)
  return found.map((f, i) => ({
    ...f,
    label: text.slice(found[i - 1]?.end ?? 0, f.start),
    after: text.slice(f.end, found[i + 1]?.start),
    // 文字の幅はそろっているとみなす
    x: cell.x + (cell.width * f.start) / text.length,
    width: (cell.width * (f.end - f.start)) / text.length,
  }))
}

/** 実際にある日だけを返す。 */
function toDay(year: number, month: number, day: number): string | null {
  const date = new Date(Date.UTC(year, month - 1, day))
  if (date.getUTCMonth() !== month - 1 || date.getUTCDate() !== day) return null
  return date.toISOString().slice(0, 10)
}
