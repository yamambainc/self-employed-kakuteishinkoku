import { useState, type SyntheticEvent } from 'react'

import { api, toApiError, unwrap, type Schemas } from '../api/client'
import { useCommand, useReload } from '../api/hooks'
import { parseYen, yen } from '../format'
import { isPdf } from '../pdf/read'
import { openPdf, usePdf } from '../pdf/usePdf'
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
 * 仕訳を選ぶと、利用者が入れていない欄に、仕訳の値を入れる。PDF から読んだ値は、利用者が押したときだけ入れる。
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
  const { found, isReading } = usePdf(file)
  // 候補から選んだ値。直すと、PDF からの値とは示さない
  const [picked, setPicked] = useState<{ day?: string; money?: string }>({})
  const partner =
    typedPartner ?? (entry ? onlyPartner(entry.lines.map((l) => l.partner_id)) : initialPartner)
  const reload = useReload()
  const choose = (next: Schemas['JournalEntry'] | null) => {
    setChosen(next)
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
      <p>
        <b>{file.name}</b>{' '}
        {isPdf(file) && (
          <button type="button" className="link sm" onClick={() => openPdf(file)}>
            開いて確かめる
          </button>
        )}{' '}
        {isReading && <span className="sub sm">日付と金額を読み取っています</span>}
      </p>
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
          {picked.day !== undefined && typedDay === picked.day && (
            <span className="tag ac" style={{ alignSelf: 'start' }}>
              PDF から
            </span>
          )}
        </Field>
        <Field label="金額" error={error?.at('/amount')}>
          <input
            className="in num"
            inputMode="numeric"
            style={{ width: 110 }}
            value={money}
            onChange={(e) => setMoney(e.target.value)}
          />
          {picked.money !== undefined && typedMoney === picked.money && (
            <span className="tag ac" style={{ alignSelf: 'start' }}>
              PDF から
            </span>
          )}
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
      <Choices
        label="取引日"
        values={found.days}
        current={day}
        onPick={(value) => {
          setDay(value)
          setPicked({ ...picked, day: value })
        }}
      />
      <Choices
        label="金額"
        values={found.amounts.map(yen)}
        current={money}
        onPick={(value) => {
          setMoney(value)
          setPicked({ ...picked, money: value })
        }}
      />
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

/** PDF から読んだ候補。利用者が押すまで、欄には入れない。 */
function Choices({
  label,
  values,
  current,
  onPick,
}: {
  label: string
  values: string[]
  current: string
  onPick: (value: string) => void
}) {
  if (values.length === 0) return null
  return (
    <div
      className="row"
      role="group"
      aria-label={`PDF から読んだ${label}`}
      style={{ marginTop: 6 }}
    >
      <span className="sub sm">PDF にある{label}の候補</span>
      {values.map((v) => (
        <button
          key={v}
          type="button"
          className="btn s"
          aria-pressed={v === current}
          onClick={() => onPick(v)}
        >
          {v}
        </button>
      ))}
    </div>
  )
}
