/** PDF の文字から、取引日と金額の候補を読み取る。どれを使うかは、利用者が決める。 */

/** 1 ページの中の、ひと続きの文字。y は下に向かって増える。 */
export interface Item {
  text: string
  x: number
  y: number
  width: number
  /** 文字の高さ */
  size: number
}

/** 候補。証憑の値らしいものから並べる。 */
export interface Found {
  days: string[]
  amounts: number[]
}

export const NOTHING: Found = { days: [], amounts: [] }

interface Value {
  day?: string
  amount?: number
  /** 円の印が付いているか */
  isMarked: boolean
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

const MAX_CHOICES = 3

// 2 桁の年は、ほかの番号と紛れないように、20 から 39 までを読む
const DATE =
  /(?:(20\d\d|[23]\d(?=[年/.]))|(令和|平成|R|H)\s*(\d{1,2}|元))\s*([年/.-])\s*(\d{1,2})\s*[月/.-]\s*(\d{1,2})(?!\d)(?:\s*日)?/g
const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']
/** 「July 5, 2026」 */
const ENGLISH_DATE = /\b([a-z]{3})[a-z]*\.? (\d{1,2}), (20\d\d)(?!\d)/gi
// 円記号は、文字コードによって \ になる
const AMOUNT = /([¥\\]\s*)?(\d{1,3}(?:,\d{3})+|\d+)(\s*円)?/g

const STARTS_RANGE = /^(?:\([^)]*\))?(?:\d{1,2}:\d{2}(?::\d{2})?)?(?:[~〜–—-]|から)/
const ENDS_RANGE = /(?:[~〜–—-]|から)$/
/** 「2026年7月31日までに」など、日付の後に付く文字で分かる、取引日でないもの */
const NOT_DAY_AFTER =
  /^(?:まで|迄|以降|以後|以内|より|締|付?分|期限|必着|現在|設立|施行|改[定正訂])/
const DATE_LABEL =
  /(?:発行|領収|取引|利用|購入|注文|決済|請求|作成|買上)(?:年月)?日|日付|日時|date|issued|paidon/i
const OTHER_DATE =
  /期限|期日|予定|有効|登録|開始|終了|期間|次の|次回|次期|更新|締|納入|納品|検収|設立|創業|創立|施行|制定|改[定正訂]|生年|誕生|製造|賞味|消費期|due|next|renew|expir|valid|period|until|birth/i

/** 請求や支払いの額の見出し */
const PAYABLE =
  /請求|支払|領収|差引|(?:振込|引落)金?額|(?:割引|値引|利用|適用|控除)後|送料込|amount(?:paid|due)|balancedue|grandtotal/i
const WITH_TAX = /税込/
const TOTAL = /合計|総額|総計|会計|(?:利用|決済)金?額|(?:^|[^小累])計$|total/i
const PLAIN = /^(?:金額|但し?)|上記正に領収/
/** 額でない数と、今回の取引でない額 */
const NEVER = /番号|コード|no\.?$|方法|期限|前回|繰越|可能|残高|点数|数量|個数|件数|ポイント合計/i
/** 合計の一部の額 */
const PART =
  /小計|累計|税抜|税別|消費税|税額|内税|外税|対象|内訳|単価|ポイント|割引|値引|釣|預|手数料|送料|源泉|subtotal|tax|discount/i
const FOREIGN = /[$€£]\s*\d|\d\s*[$€£]|\b(?:USD|EUR|GBP|CNY|KRW|TWD|AUD|SGD|HKD)\b/

/** 並べる順。IN_TABLE 以上は、見出しの付いた額が無いときだけ候補にする */
const RANK = { PAYABLE: 0, WITH_TAX: 1, TOTAL: 2, PLAIN: 3, IN_TABLE: 4, UNLABELED: 5 }

interface Read<T> {
  value: T
  rank: number
}

/** ページごとの文字から読み取る。 */
export function readReceipt(pages: Item[][]): Found {
  const days: Read<string>[] = []
  const amounts: Read<number>[] = []
  const tables = pages.map(toRows)
  for (const rows of tables) {
    rows.forEach((row, no) => {
      row.forEach((cell, column) => {
        cell.values.forEach((v, index) => {
          const at: Place = { rows, no, column, index }
          if (v.day !== undefined) {
            const rank = dayRank(at, v)
            if (rank !== null) days.push({ value: v.day, rank })
          } else if (v.amount !== undefined) {
            const rank = amountRank(at, v)
            if (rank !== null) amounts.push({ value: v.amount, rank })
          }
        })
      })
    })
  }
  const isForeign = tables.some((rows) => rows.some((r) => r.some((c) => FOREIGN.test(c.text))))
  const labeled = amounts.filter((a) => a.rank < RANK.IN_TABLE)
  return {
    days: first(days),
    // 外貨の書類では、見出しの無い円の額は、参考の額や税のことが多い
    amounts: first(labeled.length > 0 || isForeign ? labeled : amounts),
  }
}

function first<T>(found: Read<T>[]): T[] {
  const values = found.toSorted((a, b) => a.rank - b.rank).map((f) => f.value)
  return [...new Set(values)].slice(0, MAX_CHOICES)
}

interface Place {
  rows: Cell[][]
  no: number
  column: number
  index: number
}

/** 取引日でないと分かる日付は null。 */
function dayRank(at: Place, v: Value): number | null {
  const row = at.rows[at.no] ?? []
  const after = squeeze(v.after.trim() || (row[at.column + 1]?.text ?? ''))
  const before = squeeze(v.label.trim() || (at.index === 0 ? (row[at.column - 1]?.text ?? '') : ''))
  if (STARTS_RANGE.test(after) || ENDS_RANGE.test(before) || NOT_DAY_AFTER.test(after)) return null
  const near = labelsOf(at)
  for (const label of near.length > 0 ? near : headerOf(at, v)) {
    if (OTHER_DATE.test(label)) return null
    if (DATE_LABEL.test(label)) return 0
  }
  return 1
}

/** 証憑の額でないと分かる額は null。 */
function amountRank(at: Place, v: Value): number | null {
  const after = squeeze(v.after)
  if (/^\(?(?:消費)?税等?[抜別]/.test(after)) return null
  const own = labelsOf(at)
  const labels = own.length > 0 ? own : labelsOfRow(at)
  const rank = rankOf(labels)
  if (rank === null) return null
  const header = rankOf(headerOf(at, v))
  if (rank < RANK.UNLABELED) {
    // 列の多い合計の行では、税抜や消費税の列を除く
    const count = (at.rows[at.no] ?? []).flatMap((c) => c.values).length
    return count > 1 && header === null ? null : rank
  }
  if (/^\(?税込/.test(after)) return RANK.WITH_TAX
  if (header === null) return null
  if (header < RANK.UNLABELED) return RANK.IN_TABLE
  // 印の無い数は、見出しがあるときだけ、金額とみなす
  return v.isMarked ? RANK.UNLABELED : null
}

/** 近い順の見出しで決める。 */
function rankOf(labels: string[]): number | null {
  for (const label of labels) {
    if (NEVER.test(label)) return null
    if (PAYABLE.test(label)) return RANK.PAYABLE
    if (PART.test(label)) return null
    // 税率ごとの合計を、全体の合計より先に並べない
    if (WITH_TAX.test(label) && !/^\d+%/.test(label)) return RANK.WITH_TAX
    if (TOTAL.test(label)) return RANK.TOTAL
    if (PLAIN.test(label)) return RANK.PLAIN
  }
  return RANK.UNLABELED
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

/** 値の上にある、列の見出し。値のある行と、ほかの列だけの行は飛ばす。 */
function headerOf({ rows, no }: Place, v: Value): string[] {
  for (let i = no - 1; i >= 0; i--) {
    const [row, below] = [rows[i] ?? [], rows[i + 1] ?? []]
    const [a, b] = [row[0], below[0]]
    if (!a || !b || b.y - a.y > Math.max(a.size, b.size) * 4) return []
    if (row.some((c) => c.values.length > 0)) continue
    const overlap = (c: Cell) =>
      Math.min(c.x + c.width, v.x + v.width) - Math.max(c.x, v.x) + c.size
    const cell = row.toSorted((c, d) => overlap(d) - overlap(c))[0]
    if (cell && overlap(cell) > 0) return meaningful([cell.text])
  }
  return []
}

const squeeze = (text: string) =>
  text
    .replace(/\s/g, '')
    .replace(/消費税等?(?:\(?\d+%\)?)?込み?/g, '税込')
    .replace(/incl[a-z.]*tax/gi, '税込')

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
      // 合計と額の間の「（内消費税 ¥300）」は、合計の見出しを隠すので除く
      const text = c.text.normalize('NFKC').replace(/\((?:内|うち)[^()]*\)/g, blank)
      return { ...c, text, values: valuesIn(text, c) }
    })
  })
}

const blank = (all: string) => ' '.repeat(all.length)

function valuesIn(text: string, cell: Item): Value[] {
  const found: {
    start: number
    end: number
    day?: string
    amount?: number
    isMarked: boolean
  }[] = []
  const addDay = (start: number, all: string, day: string | null) => {
    if (day && !/[\dA-Za-z/.-]$/.test(text.slice(0, start)))
      found.push({ start, end: start + all.length, day, isMarked: true })
  }
  for (const m of text.matchAll(DATE)) {
    const [all, west, era, no, , month, date] = m
    const start = /平成|H/.test(era ?? '') ? 1988 : 2018
    const year = west ? Number(west.padStart(4, '20')) : start + (no === '元' ? 1 : Number(no))
    addDay(m.index, all, toDay(year, Number(month), Number(date)))
  }
  for (const m of text.matchAll(ENGLISH_DATE)) {
    const month = MONTHS.indexOf((m[1] ?? '').toLowerCase()) + 1
    addDay(m.index, m[0], toDay(Number(m[3]), month, Number(m[2])))
  }
  // 日付の数を、金額として読まない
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
