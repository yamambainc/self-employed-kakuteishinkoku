/** PDF の文字から、取引日と金額の候補を読み取る。並べる順は order.ts、意味を言い切れるかは sure.ts で決める。 */
import { amountOrder, dayOrder, type Adjustment } from './order'
import {
  hasAmountNote,
  hasTime,
  isAmountLabel,
  isDateLabel,
  isIncluded,
  isPlainAfterAmount,
  isPlainAfterDate,
  isPlainBeside,
  isNetOf,
  isSumWithTax,
  mayExcludeTax,
  isTitle,
  kindOf,
  type Kind,
} from './sure'

/** 1 ページの中の、ひと続きの文字。y は下に向かって増える。 */
export interface Item {
  text: string
  x: number
  y: number
  width: number
  /** 文字の高さ */
  size: number
}

/** 証憑の値らしいものから並べた候補。先頭を自動で欄に入れる。 */
export interface Candidates<T> {
  values: T[]
  /** 候補が 1 つだけで、書類の中の文字から意味が分かるか。そうでなければ、利用者に確かめてもらう */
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
  /** 負の額 */
  isNegative?: boolean
  /** 単位などが付き、円の額として読めない数 */
  isBroken?: boolean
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
const OTHER_DATE =
  /前回|前月|期限|期日|予定|有効|登録|開始|終了|期間|次の|次回|次期|更新|締|設立|創業|創立|施行|制定|改[定正訂]|生年|誕生|製造|賞味|消費期|due|next|renew|expir|valid|period|until|birth/i

/** 請求や支払いの額の見出し */
const PAYABLE =
  /請求|支払|領収|差引|精算金?額|負担金?額|(?:振込|引落)金?額|(?:引き?|利用|使用|適用|控除|徴収|充当|相殺|調整).{0,2}後|(?:送料|手数料|諸費用)[^抜別]*込|amount(?:paid|due)|balancedue|grandtotal/i
const WITH_TAX = /税込/
const TOTAL = /合計|総額|総計|会計|(?:利用|決済)金?額|(?:^|[^小累])計$|total/i
const PLAIN = /^(?:金額|但し?)|上記正に領収/
/** 額でない数と、今回の取引でない額 */
const NEVER =
  /番号|コード(?!決済|払|支払)|no\.?$|期限|前回|前月|繰越|可能|(?<!請求|支払い?)残高|点数|数量|個数|件数|内訳|担当|窓口|伝票|端末|店舗|承認|責|人数|客数|ポイント合計/i
/** 合計に足す額。含まれていれば、ほかの額と計算が合う */
const ADDED = /^(?!.*(?:内消費税|内税|うち|対象|源泉)).*(?:消費税|税額|外税|送料|配送料|手数料)/
/** 「支払手数料」「送料(税込)」など、支払う額の全体ではない料金 */
const FEE = /^(?!.*(?:合計|総額|込)).*(?:手数料|送料|配送料)/
/** 合計から引く額 */
const REDUCED =
  /割引|値引|源泉|控除|相殺|充当|クーポン|(?:ポイント).{0,4}(?:利用|使用|支払)|(?:利用|使用)ポイント/
/** 合計の一部の額と、預かった額 */
const PART =
  /小計|累計|税抜|税別|消費税|税額|内税|外税|対象|単価|ポイント|割引|値引|釣|預|印紙|送料|源泉|subtotal|tax|discount/i
const FOREIGN =
  /[$€£]\s*\d|\d\s*[$€£]|\b(?:USD|EUR|GBP|CNY|KRW|TWD|AUD|SGD|HKD|CHF|CAD|NZD|THB|INR|RMB|VAT)\b|\bin [A-Z]{3}\b/

/** 並べる順。IN_TABLE 以上は、合計などの見出しが、その行に無い額 */
export const RANK = { PAYABLE: 0, WITH_TAX: 1, TOTAL: 2, PLAIN: 3, IN_TABLE: 4, UNLABELED: 5 }

/** 取引日の見出しがあるもの、題名のすぐ下などにあるもの、そのほか、印刷した日かもしれないもの */
export const RANK_DAY = { LABELED: 0, PLACED: 1, OTHER: 2, PRINTED: 3 }

export interface Rank {
  rank: number
  isSure: boolean
}

export interface Read<T> extends Rank {
  value: T
  /** 近い順の見出し */
  labels: string[]
  /** 次回や前回の欄にあるか */
  isOtherTime: boolean
  /** 書類の初めから数えた行 */
  row: number
}

/** 候補にしない額の意味。合計に足す額、合計から引く額、合計の一部の額、証憑の額でない額 */
type Other = 'ADDED' | 'REDUCED' | 'PART' | 'NEVER'

/** 候補にした額と、しなかった額 */
export interface AmountRead extends Read<number> {
  isMarked: boolean
  role: 'CANDIDATE' | Other | 'NEGATIVE' | 'BROKEN' | 'NUMBER'
  /** 現金で受け取った額か。お釣りがあると、合計より大きい */
  isCash: boolean
}

/** ページごとの文字から読み取る。 */
export function readReceipt(pages: Item[][]): Found {
  const tables = pages.map(toRows)
  const texts = tables.flatMap((rows) => rows.flat().map(textOf))
  const kind = kindOf(texts)
  const days: Read<string>[] = []
  const amounts: AmountRead[] = []
  let count = 0
  for (const rows of tables) {
    // 「次回のお支払い」や「前回」の下の値は、今回の値ではない
    let isNext = false
    for (const [no, row] of rows.entries()) {
      count++
      // 「前回｜入金｜今回」のような列の見出しは除く
      const [only] = row
      isNext ||=
        row.length === 1 &&
        only?.values.length === 0 &&
        /^(?:次回|翌月|来月|前回|前月)/.test(textOf(only))
      for (const [column, cell] of row.entries()) {
        for (const [index, v] of cell.values.entries()) {
          const at: Place = { rows, no, column, index }
          if (v.day !== undefined) {
            const rank = dayRank(at, v, kind)
            if (rank)
              days.push({
                value: v.day,
                row: count,
                ...rank,
                isSure: rank.isSure && !isNext,
                isOtherTime: isNext,
              })
          } else if (v.amount !== undefined) {
            const rank = amountRank(at, v)
            amounts.push({
              value: v.amount,
              row: count,
              ...rank,
              isSure: rank.isSure && !isNext,
              isOtherTime: isNext,
            })
          }
        }
      }
    }
  }
  const all = tables.flatMap((rows) => rows.flat().map((c) => squeeze(c.text)))
  const isReissued = all.some((t) => /再発行|reissue/i.test(t))
  const isForeign = tables.some((rows) => rows.some((r) => r.some((c) => FOREIGN.test(c.text))))
  // 支払う額は、合計に足す額と引く額から計算で確かめられることがある
  const totals = amounts
    .filter((a) => a.role === 'CANDIDATE' && a.rank < RANK.IN_TABLE)
    .map((a) => a.value)
  const adjustments: Adjustment[] = amounts.flatMap((a) =>
    a.role === 'ADDED' ? [a.value] : ['REDUCED', 'NEGATIVE'].includes(a.role) ? [-a.value] : [],
  )
  const found = first(likelyAmounts(amounts, isForeign), (a) => amountOrder(a, totals, adjustments))
  const [value] = found.values
  return {
    days: first(
      days.map((d) => ({ ...d, isSure: d.isSure && !isReissued })),
      (d) => dayOrder(d, kind),
    ),
    amounts: {
      ...found,
      isSure:
        found.isSure &&
        kind !== null &&
        !isForeign &&
        value !== undefined &&
        !all.some(hasAmountNote) &&
        isFinal(value, amounts) &&
        (!all.some(mayExcludeTax) || isTaxIncluded(value, amounts)) &&
        (!all.some((t) => t.includes('源泉')) || isAfterWithholding(value, amounts)),
    },
  }
}

/** 見出しの付いた額と、それが支払う額でないかもしれないときの、ほかの額。 */
function likelyAmounts(amounts: AmountRead[], isForeign: boolean): AmountRead[] {
  const found = amounts.filter((a) => a.role === 'CANDIDATE')
  const labeled = found.filter((a) => a.rank < RANK.IN_TABLE)
  const unlabeled = found.filter((a) => a.rank >= RANK.IN_TABLE)
  if (labeled.length === 0) {
    // 外貨の書類では、見出しの無い円の額は、参考の額や税のことが多い
    if (isForeign) return []
    // 見出しも円の印も無い数は、額とは限らない
    const marked = unlabeled.filter((a) => a.rank === RANK.IN_TABLE || a.isMarked)
    return marked.map((a) => ({ ...a, isSure: a.isSure && unlabeled.length === 1 }))
  }
  const largest = Math.max(...labeled.map((a) => a.value))
  const last = Math.max(...labeled.map((a) => a.row))
  return [
    ...labeled,
    // 知らない見出しの額でも、合計より大きいか、合計の後にあれば、支払う額かもしれない
    ...unlabeled.filter((a) =>
      a.value > largest ? !a.isCash : a.rank === RANK.UNLABELED && a.row > last,
    ),
  ]
}

/** value を、ほかの額で増やしたり減らしたりしないか。 */
function isFinal(value: number, amounts: AmountRead[]): boolean {
  const own = amounts.filter((a) => a.role === 'CANDIDATE' && a.value === value)
  const last = Math.max(...own.map((a) => a.row))
  // 読めなかった額が、支払う額かもしれない
  if (amounts.some((a) => a.role === 'BROKEN')) return false
  const after = amounts.filter((a) => a.row >= last)
  if (after.some((a) => a.role === 'NEGATIVE' || a.role === 'REDUCED')) return false
  // 合計より大きい数は、口座番号などとみなす
  if (after.some((a) => a.role === 'NUMBER' && a.value <= value)) return false
  const plain = amounts.filter((a) => !['NEGATIVE', 'NUMBER'].includes(a.role) && a.value !== value)
  const values = plain.map((a) => a.value)
  const parts = plain.filter((a) => ['PART', 'ADDED'].includes(a.role))
  // 見出しの無い額は、ほかの額が無いか、内訳の和と一致するときだけ
  if (own.every((a) => a.rank >= RANK.PLAIN && a.rank !== RANK.IN_TABLE) && plain.length > 0)
    return (
      isIncluded(
        value,
        parts.map((a) => a.value),
        values,
      ) &&
      parts.length === plain.length &&
      parts.some((a) => a.role === 'ADDED')
    )
  return isIncluded(
    value,
    parts.filter((a) => a.role === 'ADDED' && a.row >= last).map((a) => a.value),
    values,
  )
}

/** 税抜の額のある書類で、value が税込の額だと、計算で確かめられるか。 */
const isTaxIncluded = (value: number, amounts: AmountRead[]): boolean =>
  isSumWithTax(
    value,
    amounts.filter((a) => a.role === 'ADDED').map((a) => a.value),
    amounts.filter((a) => a.role !== 'NUMBER' && a.role !== 'ADDED').map((a) => a.value),
  )

/** 源泉徴収のある書類で、value が、引いた後の請求額か。 */
const isAfterWithholding = (value: number, amounts: AmountRead[]): boolean =>
  amounts.some((a) => a.value === value && a.rank === RANK.PAYABLE) &&
  isNetOf(
    value,
    amounts.filter((a) => a.role === 'REDUCED' || a.role === 'NEGATIVE').map((a) => a.value),
    amounts.filter((a) => !['NUMBER', 'REDUCED', 'NEGATIVE'].includes(a.role)).map((a) => a.value),
  )

function first<T>(found: Read<T>[], order: (read: Read<T>) => number): Candidates<T> {
  const sorted = found.map((f) => ({ ...f, order: order(f) })).toSorted((a, b) => a.order - b.order)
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
function dayRank(at: Place, v: Value, kind: Kind): (Rank & { labels: string[] }) | null {
  const row = at.rows[at.no] ?? []
  const after = squeeze(v.after.trim() || (row[at.column + 1]?.text ?? ''))
  const before = squeeze(v.label.trim() || (at.index === 0 ? (row[at.column - 1]?.text ?? '') : ''))
  if (STARTS_RANGE.test(after) || ENDS_RANGE.test(before) || NOT_DAY_AFTER.test(after)) return null
  const near = labelsOf(at)
  const labels = near.length > 0 ? near : headerOf(at, v)
  const isPlain = kind !== null && isPlainAfterDate(textAfter(at, v))
  // 「2026年7月31日発行」は、後の文字を見出しとみなす
  // ページの下のほうにあるものは、様式を作った日のことがある
  const isIssued = near.length === 0 && /発行$/.test(after) && at.no <= at.rows.length / 2
  const isSure = isPlain && (isIssued || isDateLabel(labels, kind))
  for (const label of labels) {
    if (OTHER_DATE.test(label)) return null
    if (DATE_LABEL.test(label)) return { rank: RANK_DAY.LABELED, isSure, labels }
  }
  // 「2026年8月31日お引き落とし」は、後の文字を見出しとみなす
  const meaning = labels.length > 0 ? labels : meaningful([after])
  if (isSure || (isPlain && isUnderTitle(at, v, near, kind)))
    return { rank: RANK_DAY.PLACED, isSure: true, labels: meaning }
  const isPrinted = near.length === 0 && at.no === 0
  return { rank: isPrinted ? RANK_DAY.PRINTED : RANK_DAY.OTHER, isSure: false, labels: meaning }
}

/** 見出しの無い日付が、領収書の題名や宛名のすぐ下か、レジの時刻の付いた行にあるか。 */
function isUnderTitle({ rows, no, column }: Place, v: Value, near: string[], kind: Kind): boolean {
  // ページのいちばん上は、印刷した日時のことがある
  if (kind === 'REGISTER') return near.length === 0 && no > 0 && hasTime(squeeze(v.after))
  // 右に「2泊」などがあれば、書類の日付とは限らない
  const beside = (rows[no]?.slice(column + 1) ?? []).map(textOf).filter(Boolean)
  if (kind !== 'RECEIPT' || beside.some((t) => !isPlainBeside(t) && !/^no/i.test(t))) return false
  const isHead = (t: string) => isTitle(t) || /^no[.:]?[\w-]*$/i.test(t)
  if (near.length > 0) return near.every(isHead)
  const above = (rows[no - 1] ?? []).map(textOf).filter(Boolean)
  return above.length > 0 && above.every((t) => isHead(t) || /(?:様|御中|殿)$/.test(t))
}

/** すぐ右の文字。離れたセルの文字は、ほかの欄とみなす。 */
function textAfter({ rows, no, column }: Place, v: Value): string {
  const [cell, next] = [rows[no]?.[column], rows[no]?.[column + 1]]
  const isNear = cell && next && next.x - cell.x - cell.width < cell.size * 3
  return squeeze(v.after + (isNear && cell.values.at(-1) === v ? next.text : ''))
}

/** 同じ行の右に、額の意味を変える文字が無いか。ほかの値の見出しは見ない。 */
function isLastPlain({ rows, no, column }: Place): boolean {
  const right = rows[no]?.slice(column + 1) ?? []
  if (right.some((c) => c.values.length > 0)) return true
  return right.map(textOf).every((t) => isPlainAfterAmount(t) || isPlainBeside(t))
}

/** 額の意味と、候補としての順。 */
function amountRank(at: Place, v: Value): Omit<AmountRead, 'value' | 'row' | 'isOtherTime'> {
  const after = squeeze(v.after)
  const own = labelsOf(at)
  const labels = own.length > 0 ? own : labelsOfRow(at)
  const base = {
    rank: RANK.UNLABELED,
    isSure: false,
    isMarked: v.isMarked,
    isCash: labels.some((t) => t.includes('現金')),
    labels,
  }
  if (v.isNegative) return { ...base, role: 'NEGATIVE' }
  const isPlain = !v.isMarked && !v.isGrouped
  // 「お支払方法 カード 1234」「領収書 1234」の番号
  if (isPlain && labels.some((t) => t.includes('方法') || isTitle(t)))
    return { ...base, role: 'NEVER' }
  const found = rankOf(labels)
  // 全額をポイントなどで払うと、支払う額が 0 円になる
  if (v.amount === 0) return { ...base, role: found === RANK.PAYABLE ? 'BROKEN' : 'NEVER' }
  if (typeof found === 'string') return { ...base, role: found }
  if (v.isBroken) return { ...base, role: 'BROKEN' }
  if (/^\(?(?:消費)?税等?[抜別]/.test(after)) return { ...base, role: 'PART' }
  const isClear = isPlainAfterAmount(textAfter(at, v)) && isLastPlain(at)
  const headers = headerOf(at, v).filter((t) => !isTitle(t))
  const header = rankOf(headers)
  const candidate = { ...base, role: 'CANDIDATE' as const }
  if (found < RANK.UNLABELED) {
    // 列の多い合計の行では、税抜や消費税の列を除く
    const count = (at.rows[at.no] ?? []).flatMap((c) => c.values.filter((x) => x.amount)).length
    if (count > 1 && typeof header === 'string') return { ...base, role: header }
    // 印も区切りも無い長い数は、番号かもしれない
    const isNumber = isPlain && (v.amount ?? 0) >= 1000
    const isSure =
      isClear &&
      !isNumber &&
      (isAmountLabel(labels) || labels[0] === '金額' || labels.every(isTitle))
    return { ...candidate, rank: found, isSure }
  }
  if (/^\(?税込/.test(after))
    return { ...candidate, rank: RANK.PLAIN, isSure: isClear && labels.length === 0 }
  if (typeof header === 'string') return { ...base, role: header }
  if (header < RANK.UNLABELED) {
    // 見出しの下に 1 行だけある額は、見出しの額そのものとみなす
    const isOnly = labels.length === 0 && !hasValueBelow(at, v)
    const isSure = isOnly && isClear && isAmountLabel(headers)
    return { ...candidate, rank: isSure ? header : RANK.IN_TABLE, isSure, labels: headers }
  }
  // 印も区切りも無い数は、見出しがあるときだけ、金額とみなす
  if (isPlain) return { ...base, role: labels.length > 0 ? 'NUMBER' : 'NEVER' }
  const isHeaderPlain = headers.every((t) => /(?:様|御中|殿)$/.test(t))
  return {
    ...candidate,
    isSure: v.isMarked && isClear && isHeaderPlain && labels.every(isTitle),
  }
}

/** すぐ下の行の、同じ列に額があるか。 */
const hasValueBelow = ({ rows, no }: Place, v: Value): boolean =>
  (rows[no + 1] ?? []).some((c) =>
    c.values.some((x) => x.amount !== undefined && x.x < v.x + v.width && v.x < x.x + x.width),
  )

/** 近い順の見出しで決める。 */
function rankOf(labels: string[]): number | Other {
  for (const label of labels) {
    if (NEVER.test(label)) return 'NEVER'
    if (FEE.test(label.replace(/\(?税込\)?/, ''))) return 'ADDED'
    if (PAYABLE.test(label)) return RANK.PAYABLE
    if (ADDED.test(label)) return 'ADDED'
    if (REDUCED.test(label)) return 'REDUCED'
    if (PART.test(label)) return 'PART'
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

/** 値を除いた文字。 */
const textOf = (cell: Cell): string =>
  squeeze(
    cell.values.length === 0
      ? cell.text
      : (cell.values[0]?.label ?? '') + cell.values.map((v) => v.after).join(''),
  )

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
  const found: (Omit<Value, 'label' | 'after' | 'x' | 'width'> & { start: number; end: number })[] =
    []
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
    const isGrouped = digits.includes(',')
    const amount = Number(digits.replaceAll(',', ''))
    const isNegative = /(?:^|[^\d)])[-−△▲]\s*$/.test(before)
    // 電話番号、時刻、数量、率、途中で切れた数、単位の付いた数を除く
    const isBroken =
      /(?:[-−\dA-Za-z,./]|\d:)$/.test(before) ||
      /\d[,.]?\s$/.test(before) ||
      /^(?:[\d,.:/%A-Za-z万千億]|-\d|\s[\d,.万千億])/.test(after)
    if (isNegative || isBroken) {
      if (amount > 0 && (isMarked || isGrouped || isNegative))
        found.push({ start, end, amount, isMarked, isGrouped, isNegative, isBroken })
      continue
    }
    if (digits === '0') {
      found.push({ start, end, amount, isMarked, isGrouped })
      continue
    }
    if (
      !isMarked &&
      (digits.length < 3 ||
        digits.startsWith('0') ||
        /^\s*[年月日時分個点件枚本回名人台式月号]/.test(after))
    )
      continue
    if (amount > 0 && amount < 1e13) found.push({ start, end, amount, isMarked, isGrouped })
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
