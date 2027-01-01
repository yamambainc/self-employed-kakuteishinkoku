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
 * 利用者が入れていない欄には、PDF から読んだ値か、仕訳の値を入れる。どちらもあれば、証憑そのものの値である、
 * PDF から読んだ値を使う。ただし、読み終わる前に見えていた値は変えない。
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
  const otherDay = entry?.entry_date ?? date
  const total = entry?.amount ?? amount
  const otherMoney = total ? yen(total) : ''
  // PDF の値を使わない欄。読み終わったときに値が見えていた欄と、利用者がほかの値を選んだ欄
  const [unused, setUnused] = useState({ day: false, amount: false })
  const { found, isReading } = usePdf(file, () => {
    setUnused({ day: otherDay !== '', amount: otherMoney !== '' })
  })
  const pdfDay = found.days.isSure ? found.days.values[0] : undefined
  const pdfAmount = found.amounts.isSure ? found.amounts.values[0] : undefined
  const readDay = unused.day ? undefined : pdfDay
  const readAmount = unused.amount ? undefined : pdfAmount
  const day = typedDay ?? readDay ?? otherDay
  const money = typedMoney ?? (readAmount === undefined ? otherMoney : yen(readAmount))
  const isDayRead = typedDay === null && readDay !== undefined
  const isAmountRead = typedMoney === null && readAmount !== undefined
  const source = entry ? '仕訳' : '入力中の内容'
  const partner =
    typedPartner ?? (entry ? onlyPartner(entry.lines.map((l) => l.partner_id)) : initialPartner)
  const reload = useReload()
  const choose = (next: Schemas['JournalEntry'] | null) => {
    setChosen(next)
    // 消して空にした欄には、選んだ仕訳の値を入れる
    setUnused((v) =>
      next
        ? { day: v.day || typedDay === '', amount: v.amount || typedMoney === '' }
        : { day: false, amount: false },
    )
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
          day={typedDay ?? readDay ?? ''}
          amount={typedMoney === null ? (readAmount ?? null) : parseYen(typedMoney)}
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
          {isDayRead && (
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
          {isAmountRead && (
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
      {(isDayRead || isAmountRead) && (
        <p className="sub sm">PDF の文字から読み取った値です。合っているか確かめてください。</p>
      )}
      {isDayRead && otherDay && otherDay !== readDay && (
        <p className="sub sm">
          {source}の取引日は {otherDay} です。{' '}
          <button
            type="button"
            className="link sm"
            onClick={() => setUnused({ ...unused, day: true })}
          >
            {otherDay} にする
          </button>
        </p>
      )}
      {isAmountRead && otherMoney && total !== readAmount && (
        <p className="sub sm">
          {source}の金額は {otherMoney} です。{' '}
          <button
            type="button"
            className="link sm"
            onClick={() => setUnused({ ...unused, amount: true })}
          >
            {otherMoney} にする
          </button>
        </p>
      )}
      {typedDay === null && !isDayRead && found.days.values.some((v) => v !== day) && (
        <Choices label="取引日" values={found.days.values} onPick={setDay} />
      )}
      {typedMoney === null &&
        !isAmountRead &&
        found.amounts.values.some((v) => v !== parseYen(money)) && (
          <Choices label="金額" values={found.amounts.values.map(yen)} onPick={setMoney} />
        )}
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

/** PDF にある、欄に入れていない値。利用者が選ぶまで、欄には入れない。 */
function Choices({
  label,
  values,
  onPick,
}: {
  label: string
  values: string[]
  onPick: (value: string) => void
}) {
  return (
    <p className="sub sm">
      PDF にある{label}の候補:{' '}
      {values.map((v) => (
        <button key={v} type="button" className="btn s" onClick={() => onPick(v)}>
          {v}
        </button>
      ))}
    </p>
  )
}
