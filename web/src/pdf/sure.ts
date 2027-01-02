/**
 * 読み取った値を、利用者が選ばなくても欄に入れてよいかの判断。
 *
 * 書類の言い回しは数えきれないので、間違いやすい言葉を除くのではなく、見出しの全体が決めた形と一致するものだけを許す。
 * 文字はどれも、空白を除き、全角の英数字を半角にしてから渡す。
 */

/** 見出しの飾りを除く。 */
const trim = (label: string) =>
  label
    .replace(/^[■□●○◆◇▼★☆※・*【[「<(]+(?=[^)]*$)/, '')
    .replace(/[】\]」>:;…・.=＝]+$/, '')
    .replace(/(?<=額)金$/, '')

const VERB = '(?:請求|領収|支払い?|利用|注文|購入|買い?上げ?|精算|決済|会計)'
const SUM = '(?:総?合計|総額|総計|計)'
const AMOUNT_LABEL = new RegExp(
  `^(?:税込)?(?:今回|今月|当月)?の?[ご御お]?(?:${SUM}(?:金額|額)?|${VERB}の?(?:${SUM}(?:金額|額)?|金額|代金|額)|請求|領収|支払い?|会計|(?<=税込)金?額)` +
    '(?:\\(?\\d+[点個件]\\)?)?(?:\\(?税込(?:み|価格)?\\)?)?$',
)
const ENGLISH_AMOUNT =
  /^(?:grand)?total(?:amount)?(?:paid|due)?(?:\(税込\))?$|^amount(?:paid|due)$/i
/** 見出しの左にあると、今回の合計と言い切れない文字 */
const QUALIFIER = /次|前|翌|予定|見積|内訳|本体|税抜|税別|年間|累計|返|分割|残/

/** 近い順の見出しが、証憑の額の見出しか。 */
export function isAmountLabel(labels: string[]): boolean {
  const isLabel = (text: string) => AMOUNT_LABEL.test(text) || ENGLISH_AMOUNT.test(text)
  const [nearest = '', ...others] = labels.map(trim)
  return (
    (isLabel(nearest) && !others.some((t) => QUALIFIER.test(t))) ||
    isLabel(labels.map(trim).toReversed().join(''))
  )
}

const DATE_LABEL = new RegExp(
  '^(?:[ご御お]?(?:発行|領収|取引|利用|購入|注文|請求|精算|買い?上げ?)(?:年月)?日[付時]?|日[付時])$',
)
const ENGLISH_DATE =
  /^(?:date(?:ofissue|issued|ofpurchase)?|(?:issue|invoice|receipt|order|purchase|transaction)date|issued(?:on)?)$/i
/** 領収書では取引日、請求書では先の日付のことが多い */
const PAY_DATE = /^(?:お?支払い?|決済)(?:年月)?日時?$|^(?:datepaid|paymentdate|paid(?:on)?)$/i

/** 近い順の見出しが、取引日の見出しか。 */
export function isDateLabel(labels: string[], kind: Kind): boolean {
  const [nearest = '', ...others] = labels.map(trim)
  if (others.some((t) => QUALIFIER.test(t))) return false
  const isPaid = kind === 'RECEIPT' && PAY_DATE.test(nearest)
  return DATE_LABEL.test(nearest) || ENGLISH_DATE.test(nearest) || isPaid
}

/** 額の後にあってもよい文字。単位や「+税」があれば、見えている額と支払う額が違う。 */
export const isPlainAfterAmount = (text: string) =>
  /^(?:[-ー―–—]|也|円)*(?:\(?税込(?:み|価格)?\)?)?[*※]?$/.test(text)
/** 日付の後にあってもよい文字。 */
export const isPlainAfterDate = (text: string) =>
  /^(?:\([月火水木金土日祝・]+\))?(?:\d{1,2}:\d{2}(?::\d{2})?(?:レジ.*)?)?(?:付?発行)?$/.test(text)
export const hasTime = (text: string) => /^(?:\([月火水木金土日祝・]+\))?\d{1,2}:\d{2}/.test(text)

/** 書類の種類。分からないものと、領収書でも請求書でもないものは null */
export type Kind = 'RECEIPT' | 'INVOICE' | null

const TAIL = '(?:\\([^)]*\\)|[/兼].*|no[.:]?.*|[\\d-]+)?$'
const RECEIPT = new RegExp(
  `^.{0,20}(?:領収[書証]?|レシート|receipt|(?:利用|購入|取引|買い?上げ?)明細書?)${TAIL}`,
  'i',
)
const INVOICE = new RegExp(`^.{0,20}(?:請求(?:書|明細書?)|invoice)${TAIL}`, 'i')
const OTHER_KIND =
  /(?:見積|返金|払い?戻し?|返品|取り?消し?|キャンセル|納品|注文|発注|契約|申込|予約|支払い?通知|入金予定)[^。、]{0,6}(?:書|票|伝票|通知|控え?|明細|確認)$|^(?:御?見積|返金|取り?消し?|(?:refund|void|cancel).*|creditnote|quotation|quote|estimate|proforma.*)$/i
const REGISTER = /お?預[かり]*$|お?釣り?銭?$|^レジ|(?:8|10)%対象|収入印紙|^領収(?:金?額|日)/
const NOT_TITLE = /ではありません|発行|別途|ください/

/** 書類の題名らしい文字か。 */
export const isTitle = (text: string) =>
  !NOT_TITLE.test(text.replace(/\(.*\)/, '')) && (RECEIPT.test(text) || INVOICE.test(text))

/** cells は、書類のすべてのセルの、値を除いた文字。 */
export function kindOf(cells: string[]): Kind {
  if (cells.some((t) => OTHER_KIND.test(trim(t)))) return null
  const titles = cells.filter(isTitle)
  if (titles.some((t) => INVOICE.test(t))) return 'INVOICE'
  return titles.length > 0 || cells.some((t) => REGISTER.test(trim(t))) ? 'RECEIPT' : null
}

/** 見えている額が、円の税込の額でないことを示す注記。 */
export const hasAmountNote = (text: string) =>
  /千円|百万円|万円単位|別途|価格は税[抜別]|税[抜別]き?(?:です|表示|価格です|で表示)|税別|外税(?:です|表示|となり)|加算|含まれ|含みません|含まない|[$€£]|ドル|ユーロ|ウォン|人民元|\d元|\b(?:USD|EUR|GBP|CNY|RMB|KRW|TWD|AUD|SGD|HKD|VAT)\b/i.test(
    text,
  )

/**
 * 合計の後に書かれた消費税や送料が、合計に含まれるか。
 *
 * ほかの額に足すと合計になるか、合計などの額に含まれる消費税の計算と合えば、含まれるとみなす。
 */
export function isIncluded(total: number, extras: number[], amounts: number[]): boolean {
  const bases = new Set(amounts.filter((a) => a !== total))
  for (const a of amounts) for (const b of amounts) bases.add(a + b)
  bases.delete(total)
  const sums = (values: number[]): number[] =>
    values.reduce<number[]>((found, v) => [...found, ...found.map((f) => f + v)], [0])
  return extras.slice(0, 6).every((extra, i) => {
    const others = extras.slice(0, 6).filter((_, k) => k !== i)
    const isInside = [total, ...amounts].some((a) =>
      [10 / 110, 8 / 108].some((rate) => a <= total && Math.abs(a * rate - extra) < 1),
    )
    return isInside || sums(others).some((sum) => bases.has(total - extra - sum))
  })
}
