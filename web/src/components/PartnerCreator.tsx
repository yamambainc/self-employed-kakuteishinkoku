import { useState } from 'react'

import { api, unwrap, type Schemas } from '../api/client'
import { useCommand } from '../api/hooks'
import { ErrorNote } from './ui'

/** ほかの入力の途中で、名前だけの取引先を足す。 */
export function PartnerCreator({
  statementName,
  onDone,
}: {
  /** 明細での名前。次の入金から、この取引先と分かるように残す。 */
  statementName?: string | null
  onDone: (partner: Schemas['Partner']) => void
}) {
  const [name, setName] = useState('')
  const create = useCommand((input: Schemas['PartnerInput'], key) =>
    unwrap(api.POST('/api/books/v1/partners', { params: { header: key }, body: input })),
  )
  const save = () => {
    if (name.trim())
      create.mutate(
        {
          name: name.trim(),
          aliases: statementName ? [statementName] : [],
          invoice_registrations: [],
        },
        { onSuccess: onDone },
      )
  }
  return (
    <div className="row" style={{ margin: '8px 0' }}>
      <input
        className="in"
        aria-label="新しい取引先の名前"
        placeholder="新しい取引先の名前"
        value={name}
        onChange={(e) => setName(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
            e.preventDefault()
            e.stopPropagation()
            save()
          }
        }}
      />
      <button type="button" className="btn s" disabled={create.isPending} onClick={save}>
        この名前で追加
      </button>
      <ErrorNote error={create.error} />
    </div>
  )
}
