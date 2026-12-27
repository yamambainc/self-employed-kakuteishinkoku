import { useState } from 'react'

import { api, unwrap, type Schemas } from '../api/client'
import { useAccounts, useCommand, useSources, useYears } from '../api/hooks'
import { AccountSelect } from '../components/selects'
import { ErrorNote } from '../components/ui'

export interface Detected {
  format_name: string
  external_account_hash: string | null
  account_label: string | null
  nature: 'LEDGER' | 'DETAIL'
  period: { from: string; to: string }
}

/** 初めて取り込む口座を登録する。 */
export function SourceForm({
  detected,
  onDone,
}: {
  detected: Detected
  onDone: (source: Schemas['ImportSource']) => void
}) {
  const { data: sources = [] } = useSources()
  const { data: accounts = [] } = useAccounts()
  const { data: years } = useYears()
  const firstDay = years?.items[0]?.book_start_date ?? ''
  const [name, setName] = useState('')
  const [nature, setNature] = useState(detected.nature)
  const [account, setAccount] = useState('ordinary_deposit')
  const [chosenParent, setParent] = useState('')
  const [start, setStart] = useState('')
  const isCard = accounts.find((a) => a.code === account)?.category === 'LIABILITY'
  const ledgers = sources.filter((s) => s.nature === 'LEDGER')
  // 口座が 1 つだけなら、その口座の利用明細とする
  const parent = chosenParent || (ledgers.length === 1 ? (ledgers[0]?.id ?? '') : '')
  const create = useCommand((input: Schemas['ImportSourceInput'], key) =>
    unwrap(api.POST('/api/books/v1/import-sources', { params: { header: key }, body: input })),
  )
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        const base = {
          name,
          nature,
          external_account_hash: detected.external_account_hash,
          account_label: detected.account_label,
        }
        create.mutate(
          nature === 'LEDGER'
            ? {
                ...base,
                ledger_account_code: account,
                ...(isCard && start && { booking_started_on: start }),
              }
            : { ...base, parent_source_id: parent },
          { onSuccess: onDone },
        )
      }}
    >
      <p>
        <b>
          {detected.nature === 'DETAIL'
            ? 'この利用明細の取込元を登録します。'
            : 'この口座は、まだ登録されていません。'}
        </b>
        {detected.format_name}
        {detected.account_label && `　口座番号の下 3 桁 ${detected.account_label}`}
      </p>
      <div className="form">
        <label htmlFor="source-name">名前</label>
        <span>
          <input
            id="source-name"
            className="in"
            required
            maxLength={60}
            placeholder="事業用口座"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </span>
        <span className="lb">明細の種類</span>
        <span className="row">
          <label className="plain">
            <input
              type="radio"
              name="nature"
              checked={nature === 'LEDGER'}
              disabled={detected.nature === 'DETAIL'}
              onChange={() => setNature('LEDGER')}
            />
            口座やカードの残高が動く
          </label>
          <label className="plain">
            <input
              type="radio"
              name="nature"
              checked={nature === 'DETAIL'}
              disabled={detected.nature === 'LEDGER'}
              onChange={() => setNature('DETAIL')}
            />
            ほかの口座の支払いの内訳（デビットカードの利用明細など）
          </label>
        </span>
        {nature === 'LEDGER' ? (
          <>
            <span className="lb">この口座の科目</span>
            <span>
              <AccountSelect
                label="この口座の科目"
                value={account}
                categories={['ASSET', 'LIABILITY']}
                onChange={setAccount}
              />
              <span className="sub sm" style={{ display: 'block' }}>
                帳簿で、この口座の残高を表す科目。預金なら普通預金、クレジットカードなら未払金
              </span>
            </span>
            {isCard && (
              <>
                <label htmlFor="source-start">取引を作り始める日</label>
                <span>
                  <input
                    id="source-start"
                    type="date"
                    className="in"
                    required
                    min={firstDay}
                    value={start || firstDay}
                    onChange={(e) => setStart(e.target.value)}
                  />
                  <span className="sub sm" style={{ display: 'block' }}>
                    この日より前の明細からは、仕訳を作りません。引き落としの日に経費を計上していた期間があるときだけ、その期間の後の日にします。
                  </span>
                </span>
              </>
            )}
          </>
        ) : (
          <>
            <label htmlFor="source-parent">実際にお金が動く口座</label>
            <span>
              <select
                id="source-parent"
                className="in"
                required
                value={parent}
                onChange={(e) => setParent(e.target.value)}
              >
                <option value="">選んでください</option>
                {ledgers.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
            </span>
          </>
        )}
      </div>
      {nature === 'DETAIL' && ledgers.length === 0 && (
        <div className="note wa">
          先に、支払いに使う口座の入出金明細を取り込んでください。利用明細は、その口座の支払いに結び付けます。
        </div>
      )}
      <ErrorNote error={create.error} />
      <div className="row end" style={{ marginTop: 14 }}>
        <button type="submit" className="btn pri" disabled={create.isPending}>
          取込元を登録する
        </button>
      </div>
    </form>
  )
}
