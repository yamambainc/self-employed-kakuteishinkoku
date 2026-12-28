/** 3 桁ごとに区切る。負の値は先頭に △ を付ける。 */
export function yen(amount: number): string {
  const text = Math.abs(amount).toLocaleString('en-US')
  return amount < 0 ? `△ ${text}` : text
}

/** 事業で使う割合。割り切れなければ、分数のまま示す。 */
export function percent({
  business_num,
  business_den,
}: {
  business_num: number
  business_den: number
}): string {
  const value = (business_num * 100) / business_den
  return Number.isInteger(value * 100) ? `${value}%` : `${business_num}/${business_den}`
}

/** 入力欄の割合。「80」「80%」「37.5」「5/12」を読む。 */
export function parseRatio(text: string): { business_num: number; business_den: number } | null {
  const plain = text.normalize('NFKC').replace(/[\s%]/g, '')
  const fraction = /^(\d{1,6})\/(\d{1,6})$/.exec(plain)
  const decimal = /^(\d{1,3})(?:\.(\d{1,2}))?$/.exec(plain)
  let num: number, den: number
  if (fraction) {
    ;[num, den] = [Number(fraction[1]), Number(fraction[2])]
  } else if (decimal) {
    const digits = decimal[2] ?? ''
    ;[num, den] = [Number(`${decimal[1] ?? ''}${digits}`), 100 * 10 ** digits.length]
  } else {
    return null
  }
  return den > 0 && num <= den ? { business_num: num, business_den: den } : null
}

/** 入力欄の金額。空と、数字でない文字は null にする。 */
export function parseYen(text: string): number | null {
  const plain = text.normalize('NFKC').replace(/[,\s円]/g, '')
  return /^\d{1,13}$/.test(plain) ? Number(plain) : null
}

const JST = new Intl.DateTimeFormat('sv-SE', {
  timeZone: 'Asia/Tokyo',
  dateStyle: 'short',
  timeStyle: 'short',
})

/** UTC の日時を、日本時間の「2026-04-10 09:30」にする。 */
export function dateTime(utc: string): string {
  return JST.format(new Date(utc))
}

export const dateOf = (utc: string): string => dateTime(utc).slice(0, 10)

/** その年の今日。その年でなければ、年の終わりの日。 */
export function dayInYear(year: number, now = new Date()): string {
  const today = dateOf(now.toISOString())
  return today.startsWith(`${year}-`) ? today : `${year}-12-31`
}

/** 帳票などの初めの日付。締めた年分では、決算の仕訳をすべて含む年末とする。 */
export function reportDay(year: { year: number; state: string }, now = new Date()): string {
  return year.state === 'CLOSED' ? `${year.year}-12-31` : dayInYear(year.year, now)
}

/** 「2026-04」の終わりの日。 */
export function monthEnd(month: string): string {
  const [year = 0, no = 0] = month.split('-').map(Number)
  return new Date(Date.UTC(year, no, 0)).toISOString().slice(0, 10)
}

/** 次の月の同じ日。月の終わりの日と、次の月に無い日は、月の終わりの日にする。 */
export function nextMonth(day: string): string {
  const month = addDays(monthEnd(day.slice(0, 7)), 1).slice(0, 7)
  const end = monthEnd(month)
  const isEnd = day === monthEnd(day.slice(0, 7))
  return isEnd || day.slice(8) > end.slice(8) ? end : `${month}-${day.slice(8)}`
}

export function addDays(day: string, days: number): string {
  const date = new Date(`${day}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + days)
  return date.toISOString().slice(0, 10)
}

/** 明細の半角カナを、読みやすい全角で表示する。元の文字列は変えない。 */
export const readable = (name: string | null): string | null => name?.normalize('NFKC') ?? null

export const signed = (direction: 'IN' | 'OUT', amount: number): number =>
  direction === 'IN' ? amount : -amount

const ACTORS: Record<string, string> = { ui: '画面で登録', system: '自動で登録' }

export function actorName(actor: string): string {
  if (actor.startsWith('rule:')) return 'ルールで自動の確定'
  return ACTORS[actor] ?? `API で登録（${actor.replace(/^client:/, '')}）`
}

export const KINDS: Record<string, string> = {
  CASH: '現金',
  TRANSFER: '振込',
  DIRECT_DEBIT: '振替',
  OTHER: 'その他',
  CORRECTION: '訂正',
}

export const DOCUMENT_KINDS: Record<string, string> = {
  RECEIPT: '領収書',
  INVOICE_RECEIVED: '受け取った請求書',
  INVOICE_ISSUED: '発行した請求書',
  OTHER: 'そのほか',
  GENERATED: '保存した帳簿',
  CERTIFICATE: '証明書',
  IMPORT_FILE: '取込元のファイル',
}

export const RECEIVED_AS: Record<string, string> = {
  ELECTRONIC: '電子データ',
  PAPER_COPY: '紙の写し',
}
