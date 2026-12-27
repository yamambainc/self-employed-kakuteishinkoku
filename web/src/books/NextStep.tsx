import { Link } from 'react-router'

import { useTransactionCounts } from '../api/hooks'
import { dayInYear } from '../format'
import { useYear } from '../year'

/** 取込と仕訳が済んだ後に、次に開く画面を示す。 */
export function NextStep() {
  const { year, isOpen } = useYear()
  const counts = useTransactionCounts(year.year)
  if (!isOpen)
    return (
      <div className="note in2 row">
        <span className="grow">
          {year.year} 年分の決算は締めてあります。次は、申告の書類を作ります。
        </span>
        <Link className="btn pri" to={`/filing/years/${year.year}`}>
          申告へ進む
        </Link>
      </div>
    )
  if (!counts.data?.posted || counts.data.unposted > 0) return null
  const isOver = dayInYear(year.year) === `${year.year}-12-31`
  return (
    <div className="note in2 row">
      <span className="grow">
        {isOver
          ? '未仕訳の取引はありません。1 年分の明細を取り込み終えたら、年分の決算へ進みます。'
          : '未仕訳の取引はありません。年末まで取込と仕訳を続け、年が明けたら、年分の決算へ進みます。'}
      </span>
      {!isOver && (
        <Link className="btn" to="/books/imports">
          取り込む
        </Link>
      )}
      <Link className={isOver ? 'btn pri' : 'btn'} to={`/books/years/${year.year}`}>
        年分の決算へ進む
      </Link>
    </div>
  )
}
