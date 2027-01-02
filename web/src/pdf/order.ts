/** 候補を並べる順。小さいほど、証憑の値らしい。 */
import { RANK, RANK_DAY, type AmountRead, type Read } from './receipt'
import { isAmountLabel, isDateLabel, type Kind } from './sure'

/** 合計に足す額と、引く額（負の数） */
export type Adjustment = number

/** 見出しにあると、今回支払う額ではなさそうな文字 */
const OTHER_AMOUNT =
  /次|翌|来月|予定|限度|ポイント|年間|本年|累計|参考|仮|税抜|税別|本体|分割|見積|保証|前受|商品|品代|一人|回数|走行|文字|%|saving|before|refund/i
/** 見出しにあると、今回支払う額だと分かる文字 */
const THIS_TIME = /今回|今月|当月|差引/

/** 支払う額らしい順。同じ段では、額の大きいものを先にする。 */
export function amountOrder(
  read: Read<number>,
  totals: number[],
  adjustments: Adjustment[],
): number {
  const { value, rank, labels, isOtherTime } = read
  // 額は 13 桁までなので、段の差を超えない
  const byValue = 1 - value / 1e14
  return tier() + byValue

  function tier(): number {
    const label = labels[0] ?? ''
    const isOther = isOtherTime || labels.some((t) => OTHER_AMOUNT.test(t))
    if (!isOther && isAdjusted(value, totals, adjustments)) return 0
    if (isOther) return rank < RANK.IN_TABLE ? 8 : 11
    const isExact = isAmountLabel(labels)
    if (rank === RANK.PAYABLE) return THIS_TIME.test(label) ? 1 : isExact ? 2 : 3
    if (rank === RANK.WITH_TAX) return 4
    if (rank === RANK.TOTAL) return isExact ? 5 : 6
    if (rank === RANK.PLAIN) return 7
    if ((read as AmountRead).isCash) return 12
    return rank === RANK.IN_TABLE ? 9 : 10
  }
}

/** ほかの合計に、送料や割引などを足し引きすると、ちょうど value になるか。 */
function isAdjusted(value: number, totals: number[], adjustments: Adjustment[]): boolean {
  const sums = [...new Set(adjustments)]
    .slice(0, 6)
    .reduce<number[]>((found, a) => [...found, ...found.map((f) => f + a)], [0])
  return totals.some((t) => t !== value && sums.some((sum) => sum !== 0 && t + sum === value))
}

/** 書類を受け取った日か、取引をした日の見出し */
const MAIN_DATE =
  /発行|領収|利用|取引|購入|買い?上げ?|精算|issue|receipt|purchase|transaction|^date$/i
/** 見出しや後の文字にあると、取引日ではなさそうな文字 */
const OTHER_DAY =
  /入庫|入室|宿泊|搭乗|乗車|予約|発送|配送|届|納品|検収|公演|開[演催]|チェック|ship|deliver|stay|check|印刷|出力|改訂|版|記念|引き?落|振込|振り?替|支払|免許|保証/i

/** 取引日らしい順。同じ段では、先に書かれたものを先にする。 */
export function dayOrder({ rank, labels, isOtherTime }: Read<string>, kind: Kind): number {
  const label = labels[0] ?? ''
  const isExact = isDateLabel(labels, kind)
  if (isOtherTime) return 7
  if (isExact && (MAIN_DATE.test(label) || (kind === 'INVOICE' && label.includes('請求')))) return 0
  if (isExact || rank === RANK_DAY.PLACED) return 1
  if (labels.some((t) => OTHER_DAY.test(t))) return 5
  return rank === RANK_DAY.LABELED ? 2 : rank === RANK_DAY.OTHER ? 3 : 4
}
