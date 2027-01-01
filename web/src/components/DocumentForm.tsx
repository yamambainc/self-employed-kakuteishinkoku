import { useState, type SyntheticEvent } from 'react'

import { api, toApiError, unwrap, type Schemas } from '../api/client'
import { useCommand, useReload } from '../api/hooks'
import { parseYen, yen } from '../format'
import { EntryCandidates, onlyPartner } from './EntryCandidates'
import { AddPartner } from './PartnerDialog'
import { PartnerSelect } from './selects'
import { ErrorNote, Field } from './ui'

const FIELDS = ['/transaction_date', '/amount', '/partner_id']
type Kind = Schemas['Body_createDocument']['kind']
type ReceivedAs = Schemas['Body_createDocument']['received_as']

interface Input {
  file: File
  kind: Kind
  received_as: ReceivedAs
  transaction_date: string
  amount: number | null
  partner_id: string
  journal_entry_id: string
}

/**
 * 証憑 1 件の登録。
 *
 * 仕訳を選ぶと、利用者が入れていない欄に、仕訳の値を入れる。
 */
export function DocumentForm({
  file,
  date = '',
  amount = null,
  partner: initialPartner = '',
  entry: fixedEntry,
  canLink = false,
  submit = '登録する',
  onDone,
  onCancel,
}: {
  file: File
  date?: string
  amount?: number | null
  partner?: string
  /** 結び付ける仕訳が決まっているとき */
  entry?: Schemas['JournalEntry'] | undefined
  /** 結び付ける仕訳を、この画面で選べるようにする。 */
  canLink?: boolean
  submit?: string
  onDone: (document: Schemas['Document']) => void
  onCancel: () => void
}) {
  const [kind, setKind] = useState<Kind>('RECEIPT')
  const [receivedAs, setReceivedAs] = useState<ReceivedAs>('ELECTRONIC')
  // 利用者が入れた値。null は、まだ触っていない
  const [typedDay, setDay] = useState<string | null>(null)
  const [typedMoney, setMoney] = useState<string | null>(null)
  const [typedPartner, setPartner] = useState<string | null>(null)
  const [chosen, setChosen] = useState<Schemas['JournalEntry'] | null>(null)
  const entry = fixedEntry ?? chosen
  const day = typedDay ?? entry?.entry_date ?? date
  const total = entry?.amount ?? amount
  const money = typedMoney ?? (total ? yen(total) : '')
  const partner =
    typedPartner ?? (entry ? onlyPartner(entry.lines.map((l) => l.partner_id)) : initialPartner)
  const reload = useReload()
  const choose = (found: Schemas['JournalEntry'] | null) => {
    setChosen(found)
    // 消して空にした欄には、選んだ仕訳の値を入れる
    setDay((v) => v || null)
    setMoney((v) => v || null)
    setPartner((v) => v || null)
  }
  const create = useCommand((input: Input, key) =>
    unwrap(
      api.POST('/api/books/v1/documents', {
        params: { header: key },
        body: input as unknown as Schemas['Body_createDocument'],
        bodySerializer: () => {
          const form = new FormData()
          for (const [name, value] of Object.entries(input) as [string, unknown][]) {
            if (value instanceof File) form.append(name, value)
            else if (typeof value === 'number') form.append(name, String(value))
            else if (typeof value === 'string' && value) form.append(name, value)
          }
          return form
        },
      }),
    ),
  )
  const error = create.error ? toApiError(create.error) : null
  const save = (e: SyntheticEvent) => {
    e.preventDefault()
    e.stopPropagation()
    create.mutate(
      {
        file,
        kind,
        received_as: receivedAs,
        transaction_date: day,
        amount: parseYen(money),
        partner_id: partner,
        journal_entry_id: entry?.id ?? '',
      },
      {
        onSuccess: onDone,
        // ほかの画面で取り消された仕訳を、候補から外す
        onError: () => {
          if (entry) reload()
        },
      },
    )
  }
  return (
    <form onSubmit={save}>
      <p className="b">{file.name}</p>
      {canLink && (
        <EntryCandidates
          day={typedDay ?? ''}
          amount={parseYen(typedMoney ?? '')}
          selected={chosen}
          onSelect={choose}
          none="結び付けない（仕訳がまだ無い）"
        />
      )}
      {fixedEntry && (
        <p className="sub">
          仕訳 {fixedEntry.entry_no}　{fixedEntry.entry_date}　{fixedEntry.description}{' '}
          に結び付けます。
        </p>
      )}
      <div className="row" style={{ alignItems: 'flex-start' }}>
        <Field label="種類">
          <select className="in" value={kind} onChange={(e) => setKind(e.target.value as Kind)}>
            <option value="RECEIPT">領収書</option>
            <option value="INVOICE_RECEIVED">受け取った請求書</option>
            <option value="INVOICE_ISSUED">発行した請求書</option>
            <option value="OTHER">そのほか</option>
          </select>
        </Field>
        <Field label="受取り方">
          <select
            className="in"
            value={receivedAs}
            onChange={(e) => setReceivedAs(e.target.value as ReceivedAs)}
          >
            <option value="ELECTRONIC">電子データ</option>
            <option value="PAPER_COPY">紙の写し</option>
          </select>
        </Field>
        <Field label="取引日" error={error?.at('/transaction_date')}>
          <input type="date" className="in" value={day} onChange={(e) => setDay(e.target.value)} />
        </Field>
        <Field label="金額" error={error?.at('/amount')}>
          <input
            className="in num"
            inputMode="numeric"
            style={{ width: 110 }}
            value={money}
            onChange={(e) => setMoney(e.target.value)}
          />
        </Field>
        <Field label="取引先" error={error?.at('/partner_id')}>
          <PartnerSelect
            label="取引先"
            empty="選んでください"
            value={partner}
            onChange={setPartner}
          />
        </Field>
        <AddPartner onSaved={(saved) => setPartner(saved.id)} />
      </div>
      {receivedAs === 'PAPER_COPY' && (
        <div className="note wa">
          紙の原本も保存してください。写しだけでは、保存の要件を満たしません。
        </div>
      )}
      <ErrorNote error={create.error} hide={FIELDS} />
      <div className="row end" style={{ marginTop: 14 }}>
        <button type="button" className="btn" onClick={onCancel}>
          やめる
        </button>
        <button type="submit" className="btn pri" disabled={create.isPending}>
          {chosen ? '登録して結び付ける' : submit}
        </button>
      </div>
    </form>
  )
}
