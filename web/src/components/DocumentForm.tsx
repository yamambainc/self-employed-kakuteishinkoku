import { useRef, useState, type ReactNode, type SyntheticEvent } from 'react'

import { api, toApiError, unwrap, type Schemas } from '../api/client'
import { useCommand, useReload } from '../api/hooks'
import { parseYen, yen } from '../format'
import { isPdf } from '../pdf/read'
import { openPdf, useEntryMatch, usePdf } from '../pdf/usePdf'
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
 * 仕訳を選ぶと、空の欄に、仕訳の値を入れる。PDF から読んだ値は、1 つに決まり、読み終わったときに欄が空なら入れる。
 * そうでなければ、仕訳の額と一致する金額と、その仕訳を選ぶ。どちらでもなければ、利用者が候補を押したときだけ入れる。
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
  // 利用者でなく、PDF の金額との一致で選んだ仕訳と、その金額
  const [matched, setMatched] = useState<{ id?: string; money?: string }>({})
  const isAutoEntry = chosen !== null && chosen.id === matched.id
  const entry = fixedEntry ?? chosen
  const otherDay = entry?.entry_date ?? date
  const day = typedDay ?? otherDay
  const total = entry?.amount ?? amount
  const otherMoney = total ? yen(total) : ''
  const money = typedMoney ?? otherMoney
  // PDF から入れた値。直すと、PDF からの値とは示さない
  const [picked, setPicked] = useState<{ day?: string; money?: string }>({})
  // 利用者が触ったもの。空に戻しても、自動で入れ直さない
  const touched = useRef({ day: false, money: false, entry: false })
  const pickDay = (value: string) => {
    setDay(value)
    setPicked((v) => ({ ...v, day: value }))
  }
  const pickMoney = (value: string) => {
    setMoney(value)
    setPicked((v) => ({ ...v, money: value }))
  }
  const { found, isReading } = usePdf(file, ({ days, amounts }) => {
    const [readDay] = days.values
    const [readAmount] = amounts.values
    if (days.isSure && readDay && !day && !touched.current.day) pickDay(readDay)
    if (amounts.isSure && readAmount && !money && !touched.current.money) pickMoney(yen(readAmount))
  })
  useEntryMatch(found, canLink, (match) => {
    const value = yen(match.amount)
    const canFill = !money && !touched.current.money
    if (canFill) pickMoney(value)
    // 利用者がほかの金額を入れていれば、その仕訳とは限らない
    if (!canFill && money !== value) return
    const canChoose = match.entry && !chosen && !touched.current.entry
    if (canChoose) setChosen(match.entry)
    setMatched({ money: value, ...(canChoose && match.entry && { id: match.entry.id }) })
  })
  const isDayRead = picked.day !== undefined && typedDay === picked.day
  const isMoneyRead = picked.money !== undefined && typedMoney === picked.money
  const source = entry ? '仕訳' : '入力中の内容'
  const partner =
    typedPartner ?? (entry ? onlyPartner(entry.lines.map((l) => l.partner_id)) : initialPartner)
  const reload = useReload()
  const choose = (next: Schemas['JournalEntry'] | null) => {
    touched.current.entry = true
    setChosen(next)
    setMatched(({ money }) => (money ? { money } : {}))
    // 消して空にした欄には、選んだ仕訳の値を入れる
    setDay((v) => v || null)
    setMoney((v) => v || null)
    setPartner((v) => v || null)
  }
  // 自動で選んだ仕訳の値には戻さず、空にする
  const releaseDay = () => {
    touched.current.day = true
    setPicked(({ money }) => (money ? { money } : {}))
    setDay(isAutoEntry ? '' : null)
  }
  const releaseMoney = () => {
    touched.current.money = true
    setPicked(({ day }) => (day ? { day } : {}))
    setMoney(null)
    // 金額が合うことで選んだ仕訳なので、一緒に外す
    if (isAutoEntry) setChosen(null)
    setMatched({})
  }
  // 金額が合うことで選んだ仕訳は、利用者が別の金額に変えたら外す
  const changeMoney = (set: () => void, value: string) => {
    touched.current.money = true
    set()
    if (matched.money === undefined || parseYen(value) === parseYen(matched.money)) return
    if (isAutoEntry) setChosen(null)
    setMatched({})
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
          matchedId={matched.id}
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
        <div>
          <Field label="取引日" error={error?.at('/transaction_date')}>
            <input
              type="date"
              className={isDayRead ? 'in from-pdf' : 'in'}
              value={day}
              onChange={(e) => {
                touched.current.day = true
                setDay(e.target.value)
              }}
            />
            {!day && <Hint count={found.days.values.length} />}
          </Field>
          {isDayRead && <FromPdf label="取引日" onRelease={releaseDay} />}
          {typedDay === null && (
            <Differs text={`${source}の日付`} value={day} values={found.days.values} />
          )}
        </div>
        <div>
          <Field label="金額" error={error?.at('/amount')}>
            <input
              className={isMoneyRead ? 'in num from-pdf' : 'in num'}
              inputMode="numeric"
              style={{ width: 110 }}
              value={money}
              onChange={(e) => {
                const { value } = e.target
                changeMoney(() => setMoney(value), value)
              }}
            />
            {!money && <Hint count={found.amounts.values.length} />}
          </Field>
          {isMoneyRead && <FromPdf label="金額" onRelease={releaseMoney} />}
          {typedMoney === null && (
            <Differs
              text={`${source}の金額`}
              value={money}
              values={found.amounts.values.map(yen)}
            />
          )}
          {isMoneyRead && matched.money === money && <div className="sub sm">仕訳の額と一致</div>}
        </div>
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
        values={found.days.values}
        current={day}
        onPick={(value) => {
          touched.current.day = true
          if (value === typedDay) releaseDay()
          else pickDay(value)
        }}
      >
        {isDayRead && otherDay && otherDay !== day && (
          <Other source={source} value={otherDay} onPick={() => setDay(null)} />
        )}
      </Choices>
      <Choices
        label="金額"
        values={found.amounts.values.map(yen)}
        current={money}
        onPick={(value) => {
          if (value === typedMoney) releaseMoney()
          else changeMoney(() => pickMoney(value), value)
        }}
      >
        {isMoneyRead && otherMoney && otherMoney !== money && (
          <Other source={source} value={otherMoney} onPick={() => setMoney(null)} />
        )}
      </Choices>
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

/** 欄を空のままにした理由。 */
function Hint({ count }: { count: number }) {
  if (count === 0) return null
  return (
    <span className="sub sm">{count > 1 ? '下から選んでください' : '下で確かめてください'}</span>
  )
}

/** 仕訳などから入った値が、PDF のどの候補とも違うことを示す。 */
function Differs({ text, value, values }: { text: string; value: string; values: string[] }) {
  if (!value || values.length === 0 || values.includes(value)) return null
  return (
    <div className="sub sm" role="status">
      {text}です。
      <br />
      PDF と違います
    </div>
  )
}

/** PDF から入れた値の印。押すと、その値を外す。 */
function FromPdf({ label, onRelease }: { label: string; onRelease: () => void }) {
  return (
    <button
      type="button"
      className="tag from-pdf"
      aria-label={`PDF から入った${label}を外す`}
      onClick={onRelease}
    >
      PDF から ×
    </button>
  )
}

/** PDF の値と違う、仕訳などの値。 */
function Other({ source, value, onPick }: { source: string; value: string; onPick: () => void }) {
  return (
    <>
      <span className="sub sm">{source}の値</span>
      <button type="button" className="btn s" onClick={onPick}>
        {value}
      </button>
    </>
  )
}

/** PDF から読んだ候補。 */
function Choices({
  label,
  values,
  current,
  onPick,
  children,
}: {
  label: string
  values: string[]
  current: string
  onPick: (value: string) => void
  children: ReactNode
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
      {children}
    </div>
  )
}
