import { useState } from 'react'

import { toApiError, type Schemas } from '../api/client'
import { yen } from '../format'

const REASONS = ['修理や、今ある物を保つための費用', '複数の品の合計で、1 つは境界の額より安い']

/** 固定資産かもしれない経費を、確かめてもらうためのエラーか。 */
export function assetCandidates(error: unknown): Schemas['AssetCandidate'][] {
  if (!error) return []
  const { body } = toApiError(error)
  return body.code === 'possible_fixed_asset' ? (body.items as Schemas['AssetCandidate'][]) : []
}

export function AssetExplanation({ limit }: { limit: number }) {
  return (
    <>
      1 つ {yen(limit)}{' '}
      円以上のパソコンや備品は、買った年にすべてを経費にできません。固定資産として登録すると、使える処理から選べます。
    </>
  )
}

/** 固定資産でない理由を選ぶ欄。 */
export function ReviewReason({
  pending,
  onSubmit,
}: {
  pending: boolean
  onSubmit: (reason: string) => void
}) {
  const [choice, setChoice] = useState<string | null>(null)
  const [text, setText] = useState('')
  const reason = choice === '' ? text.trim() : (choice ?? '')
  return (
    <div
      role="radiogroup"
      aria-label="固定資産ではない理由"
      style={{ marginTop: 8 }}
      // 仕訳の入力欄の変更とは扱わない
      onChange={(e) => e.stopPropagation()}
    >
      <b>固定資産ではないとき</b>
      {[...REASONS, ''].map((x) => (
        <div key={x}>
          <label className="plain">
            <input
              type="radio"
              name="asset-reason"
              checked={choice === x}
              onChange={() => setChoice(x)}
            />
            {x || 'ほかの理由'}
          </label>{' '}
          {x === '' && choice === '' && (
            <input
              className="in"
              aria-label="ほかの理由"
              maxLength={200}
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
          )}
        </div>
      ))}
      <button
        type="button"
        className="btn s"
        style={{ marginTop: 6 }}
        disabled={!reason || pending}
        onClick={() => onSubmit(reason)}
      >
        この理由で経費にする
      </button>
    </div>
  )
}
