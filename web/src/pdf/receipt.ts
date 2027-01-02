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

/** 証憑の値らしいものから並べた候補。 */
export interface Candidates<T> {
  values: T[]
  /** 候補が 1 つだけで、書類の中の文字から意味が分かるか。そうでなければ、利用者が選ぶ */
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
  isGrouped: boolean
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
  /(?<!再)(?:発行|領収|取引|利用|購入|注文|決済|精算|請求|作成|買い?上げ?)(?:年月)?日|^日[付時]|^date|(?:issue|invoice|order|purchase|payment|transaction|receipt|billing)date|issued|paidon/i
/** 領収書では取引日、請求書では先の日付のことが多い */
const PAY_DATE = /支払い?日/
/** 日付の後にあると、取引日と言い切れない文字 */
const DOUBTFUL_AFTER = /引き?落|振り?替|振込|支払|配送|発送|予約|宿泊|到着/
/** 日付の後にあっても、意味が変わらない文字 */
const PLAIN_AFTER =
  /^(?:\([月火水木金土日祝・]+\))?(?:\d{1,2}:\d{2}(?::\d{2})?)?(?:付?発行|領収|付)?$/
const TITLE = /^(?:領収書?|領収証|請求書|レシート|receipt|invoice)$/i
const OTHER_DATE =
  /前回|前月|期限|期日|予定|有効|登録|開始|終了|期間|次の|次回|次期|更新|締|設立|創業|創立|施行|制定|改[定正訂]|生年|誕生|製造|賞味|消費期|due|next|renew|expir|valid|period|until|birth/i

/** 請求や支払いの額の見出し */
const PAYABLE =
  /請求|支払|領収|差引|(?:振込|引落)金?額|(?:引き?|利用|使用|適用|控除|徴収|充当|相殺|調整).{0,2}後|(?:送料|手数料|諸費用)[^抜別]*込|amount(?:paid|due)|balancedue|grandtotal/i
const WITH_TAX = /税込/
const TOTAL = /合計|総額|総計|会計|(?:利用|決済)金?額|(?:^|[^小累])計$|total/i
const PLAIN = /^(?:金額|但し?)|上記正に領収/
/** 額でない数と、今回の取引でない額 */
const NEVER =
  /番号|コード(?!決済|払|支払)|no\.?$|期限|前回|前月|繰越|可能|(?<!請求|支払い?)残高|点数|数量|個数|件数|内訳|担当|窓口|人数|客数|ポイント合計|手数料(?!.*込)/i
/** 合計の一部の額と、預かった額 */
const PART =
  /小計|累計|税抜|税別|消費税|税額|内税|外税|対象|単価|ポイント|割引|値引|釣|預|印紙|送料|源泉|subtotal|tax|discount/i
/** 合計でも、これから送料などを足すか、一部だけの額 */
const PARTIAL = /商品|品代|部門|頁|ページ|分割|支払い?済|年間|年額|返金|見積|概算|^\(?\d+%/
/** 合計の後にあると、支払う額が変わるもの */
const DEDUCTION =
  /(?:ポイント|クーポン).{0,4}(?:利用|使用|値引|充当|支払)|(?:利用|使用)ポイント|割引|値引|源泉|控除|相殺|充当/
const FOREIGN = /[$€£]\s*\d|\d\s*[$€£]|\b(?:USD|EUR|GBP|CNY|KRW|TWD|AUD|SGD|HKD)\b/

/** 並べる順。IN_TABLE 以上は、合計などの見出しが、その行に無い額 */
const RANK = { PAYABLE: 0, WITH_TAX: 1, TOTAL: 2, PLAIN: 3, IN_TABLE: 4, UNLABELED: 5 }

interface Rank {
  rank: number
  isSure: boolean
}

interface Read<T> extends Rank {
  value: T
  /** 書類の初めから数えた行 */
  row: number
  /** 現金で受け取った額か。お釣りがあると、合計より大きい */
  isCash?: boolean
  /** 円の印が付いているか */
  isMarked?: boolean
}

/** ページごとの文字から読み取る。 */
export function readReceipt(pages: Item[][]): Found {
  const days: Read<string>[] = []
  const amounts: Read<number>[] = []
  const deductions: number[] = []
  let hasOthers = false
  let count = 0
  const tables = pages.map(toRows)
  const text = squeeze(tables.flatMap((rows) => rows.flat().map((c) => c.text)).join('\n'))
  const isReceipt = /領収|receipt|レシート/i.test(text) && !/請求書|invoice/i.test(text)
  for (const rows of tables) {
    for (const [no, row] of rows.entries()) {
      count++
      const line = squeeze(row.map((c) => c.text).join(''))
      if (DEDUCTION.test(line) && /[1-9]/.test(line)) deductions.push(count)
      for (const [column, cell] of row.entries()) {
        for (const [index, v] of cell.values.entries()) {
          const at: Place = { rows, no, column, index }
          if (v.day !== undefined) {
            const rank = dayRank(at, v, isReceipt)
            if (rank) days.push({ value: v.day, row: count, ...rank })
          } else if (v.amount !== undefined) {
            const rank = amountRank(at, v)
            if (rank) amounts.push({ value: v.amount, row: count, isMarked: v.isMarked, ...rank })
            else if (v.isMarked || v.isGrouped) hasOthers = true
          }
        }
      }
    }
  }
  const isForeign = tables.some((rows) => rows.some((r) => r.some((c) => FOREIGN.test(c.text))))
  return {
    days: first(days),
    amounts: first(likelyAmounts(amounts, deductions, hasOthers, isForeign)),
  }
}

/** 見出しの付いた額と、それが支払う額でないかもしれないときの、ほかの額。 */
function likelyAmounts(
  found: Read<number>[],
  deductions: number[],
  hasOthers: boolean,
  isForeign: boolean,
): Read<number>[] {
  const labeled = found.filter((a) => a.rank < RANK.IN_TABLE)
  const unlabeled = found.filter((a) => a.rank >= RANK.IN_TABLE)
  if (labeled.length === 0) {
    // 外貨の書類では、見出しの無い円の額は、参考の額や税のことが多い
    if (isForeign) return []
    // 見出しも円の印も無い数は、額とは限らない
    const marked = unlabeled.filter((a) => a.rank === RANK.IN_TABLE || a.isMarked)
    return marked.map((a) => ({
      ...a,
      isSure: a.isSure && unlabeled.length === 1 && (a.rank === RANK.IN_TABLE || !hasOthers),
    }))
  }
  const largest = Math.max(...labeled.map((a) => a.value))
  const last = Math.max(...labeled.map((a) => a.row))
  return [
    ...labeled.map((a) => ({
      ...a,
      isSure:
        a.isSure &&
        !isForeign &&
        (a.rank !== RANK.PLAIN || !hasOthers) &&
        (a.rank === RANK.PAYABLE || !deductions.some((row) => row >= a.row)),
    })),
    // 知らない見出しの額でも、合計より大きいか、合計の後にあれば、支払う額かもしれない
    ...unlabeled.filter((a) =>
      a.value > largest ? !a.isCash : a.rank === RANK.UNLABELED && a.row > last,
    ),
  ]
}

function first<T>(found: Read<T>[]): Candidates<T> {
  const sorted = found.toSorted((a, b) => a.rank - b.rank)
  const values = [...new Set(sorted.map((f) => f.value))].slice(0, MAX_CHOICES)
  return { values, isSure: values.length === 1 && found.some((f) => f.isSure) }
}

interface Place {
  rows: Cell[][]
  no: number
  column: number
  index: number
}

/** 取引日でないと分かる日付は null。 */
function dayRank(at: Place, v: Value, isReceipt: boolean): Rank | null {
  const row = at.rows[at.no] ?? []
  const after = squeeze(v.after.trim() || (row[at.column + 1]?.text ?? ''))
  const before = squeeze(v.label.trim() || (at.index === 0 ? (row[at.column - 1]?.text ?? '') : ''))
  if (STARTS_RANGE.test(after) || ENDS_RANGE.test(before) || NOT_DAY_AFTER.test(after)) return null
  const near = labelsOf(at)
  const labels = near.length > 0 ? near : headerOf(at, v)
  const isClear = !DOUBTFUL_AFTER.test(after)
  for (const [i, label] of labels.entries()) {
    if (OTHER_DATE.test(label)) return null
    if (DATE_LABEL.test(label)) return { rank: 0, isSure: isClear && i === 0 }
    if (PAY_DATE.test(label)) return { rank: 1, isSure: isClear && i === 0 && isReceipt }
  }
  // 見出しの無い日付。ページのいちばん上のものは、印刷した日のことがある
  const isPlain =
    near.length > 0
      ? near.every((t) => TITLE.test(t))
      : at.no > 0 && !labels.some((t) => t.includes('日'))
  return { rank: 1, isSure: isClear && isPlain && PLAIN_AFTER.test(squeeze(v.after)) }
}

/** 証憑の額でないと分かる額は null。 */
function amountRank(at: Place, v: Value): (Rank & { isCash?: boolean }) | null {
  const after = squeeze(v.after)
  if (/^\(?(?:消費)?税等?[抜別]/.test(after)) return null
  const own = labelsOf(at)
  const labels = own.length > 0 ? own : labelsOfRow(at)
  const isPlain = !v.isMarked && !v.isGrouped
  // 「お支払方法 カード 1234」「領収書 1234」の番号
  if (isPlain && labels.some((t) => t.includes('方法') || TITLE.test(t))) return null
  const found = rankOf(labels)
  if (!found) return null
  // 印も区切りも無い長い数は、番号かもしれない
  if (isPlain && (v.amount ?? 0) >= 1000) found.isSure = false
  const headers = headerOf(at, v)
  const header = rankOf(headers)
  if (found.rank < RANK.UNLABELED) {
    // 列の多い合計の行では、税抜や消費税の列を除く
    const count = (at.rows[at.no] ?? []).flatMap((c) => c.values).length
    return count > 1 && !header ? null : found
  }
  if (/^\(?税込/.test(after)) return { rank: RANK.PLAIN, isSure: true }
  if (!header) return null
  if (header.rank < RANK.UNLABELED) {
    return {
      rank: RANK.IN_TABLE,
      isSure: header.isSure && header.rank < RANK.PLAIN && labels.length === 0,
    }
  }
  // 印も区切りも無い数は、見出しがあるときだけ、金額とみなす
  if (isPlain) return null
  return {
    rank: RANK.UNLABELED,
    isSure: v.isMarked && [...labels, ...headers].every((t) => TITLE.test(t)),
    isCash: labels.some((t) => t.includes('現金')),
  }
}

/** 近い順の見出しで決める。証憑の額でない見出しなら null。 */
function rankOf(labels: string[]): Rank | null {
  // 「(3点)」だけの文字は、見出しとみなさない
  for (const [i, label] of labels.filter((t) => !/^\(?\d+[点個件]\)?$/.test(t)).entries()) {
    const isSure = i === 0 && !PARTIAL.test(label)
    if (NEVER.test(label)) return null
    if (PAYABLE.test(label)) return { rank: RANK.PAYABLE, isSure }
    if (PART.test(label)) return null
    // 税率ごとの合計を、全体の合計より先に並べない
    if (WITH_TAX.test(label) && !/^\d+%/.test(label)) return { rank: RANK.WITH_TAX, isSure }
    if (TOTAL.test(label)) return { rank: RANK.TOTAL, isSure }
    if (PLAIN.test(label)) return { rank: RANK.PLAIN, isSure }
  }
  return { rank: RANK.UNLABELED, isSure: false }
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
    isGrouped: boolean
  }[] = []
  const addDay = (start: number, all: string, day: string | null) => {
    if (day && !/[\dA-Za-z/.-]$/.test(text.slice(0, start)))
      found.push({ start, end: start + all.length, day, isMarked: true, isGrouped: false })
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
    if (/[-−△▲\dA-Za-z,./:]$/.test(before) || /\d[,.]?\s$/.test(before)) continue
    if (/^(?:[\d,.:/%A-Za-z万千億]|-\d|\s[\d,.万千億])/.test(after)) continue
    if (
      !isMarked &&
      (digits.length < 3 ||
        digits.startsWith('0') ||
        /^\s*[年月日時分個点件枚本回名人台式月号]/.test(after))
    )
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
