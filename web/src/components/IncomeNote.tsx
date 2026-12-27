import { Link } from 'react-router'

import type { Schemas } from '../api/client'
import { yen } from '../format'

/** 入金を売上にしようとしたときの、請求の登録の案内。 */
export function IncomeNote({
  transactionId,
  guess,
}: {
  transactionId: string
  /** 源泉徴収された後の額になりうるとき、もとの請求の額。 */
  guess: Schemas['WithholdingGuess'] | null | undefined
}) {
  const link = (
    <Link className="btn s" to={`/books/invoices?receipt=${transactionId}`}>
      請求を登録する
    </Link>
  )
  if (!guess) {
    return (
      <div className="note in2">
        請求書を出した仕事の入金なら、先に売掛金で請求を登録してください。店頭の売上や広告の収入なら、このまま売上にできます。{' '}
        {link}
      </div>
    )
  }
  return (
    <div className="note wa">
      <b>源泉徴収された後の額かもしれません。</b>
      {yen(guess.total_amount)} 円の請求から、所得税 {yen(guess.withholding_amount)}{' '}
      円を引いた額と同じです。このまま売上にすると、売上が少なくなり、引かれた税金も申告に入りません。先に請求を登録してください。{' '}
      {link}
    </div>
  )
}
