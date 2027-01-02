import { useRef, useState, type ReactNode, type SyntheticEvent } from 'react'

import { api, toApiError, unwrap, type Schemas } from '../api/client'
import { useCommand, useReload } from '../api/hooks'
import { addDays, parseYen, yen } from '../format'
import { isPdf } from '../pdf/read'
import { openPdf, useEntryMatch, usePdf, type MatchQuery } from '../pdf/usePdf'
import { EntryCandidates, onlyPartner, type EntryMatch } from './EntryCandidates'
import { AddPartner } from './PartnerDialog'
import { PartnerSelect } from './selects'
import { ErrorNote, Field } from './ui'

const FIELDS = ['/transaction_date', '/amount', '/partner_id']
type Kind = Schemas['Body_createDocument']['kind']
type ReceivedAs = Schemas['Body_createDocument']['received_as']

/** 入力が落ち着いたとみなすまでの時間（ミリ秒） */
const TYPING = 600
const UNAVAILABLE = {
  HAS_DOCUMENT: '同じ額の仕訳には、もう証憑があります',
  YEAR_CLOSED: '同じ額の仕訳は、締めた年分にあります',
}

/** 仕訳の日付が、証憑の取引日の 7 日前から 14 日後までに無いか。取引日が分からなければ false */
const isFar = (entryDate: string, day: string): boolean =>
  day !== '' && (entryDate < addDays(day, -7) || entryDate > addDays(day, 14))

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
 * 欄が空なら、PDF から読んだ値の先頭を入れ、その金額と一致する仕訳を選ぶ。利用者が触った欄と、選んだ仕訳は変えない。
 * 仕訳を選ぶと、空の欄に、仕訳の値を入れる。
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
  // 利用者でなく、金額との一致で選んだ仕訳と、その金額
  const [matched, setMatched] = useState<EntryMatch & { money?: string }>({})
  const [query, setQuery] = useState<MatchQuery | null>(null)
  const isAutoEntry = chosen !== null && chosen.id === matched.id
  const entry = fixedEntry ?? chosen
  const otherDay = entry?.entry_date ?? date
  const day = typedDay ?? otherDay
  const total = entry?.amount ?? amount
  const otherMoney = total ? yen(total) : ''
  const money = typedMoney ?? otherMoney
  // PDF から入れた値。直すと、PDF からの値とは示さない
  const [picked, setPicked] = useState<{ day?: string; money?: string }>({})
  // PDF から自動で入れたが、意味を言い切れない値
  const [unsure, setUnsure] = useState({ day: false, money: false })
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
    const [readDay = ''] = days.values
    const [readAmount] = amounts.values
    const canFillDay = readDay !== '' && !day && !touched.current.day
    const canFillMoney = readAmount !== undefined && !money && !touched.current.money
    if (canFillDay) pickDay(readDay)
    if (canFillMoney) pickMoney(yen(readAmount))
    setUnsure({ day: canFillDay && !days.isSure, money: canFillMoney && !amounts.isSure })
    if (canLink && canFillMoney && !touched.current.entry)
      setQuery({ amounts: amounts.values, date: day || readDay, isRead: true, delay: 0 })
  })
  /** 利用者が変えた金額か取引日で、仕訳を選び直す。 */
  const rematch = (money: string, date: string, delay: number) => {
    const typed = parseYen(money)
    // 金額に触っていなければ、PDF のほかの候補とも照らす
    const isRead = !touched.current.money
    const amounts = isRead ? found.amounts.values : typed ? [typed] : []
    setQuery(
      canLink && amounts.length > 0 && !touched.current.entry
        ? { amounts, date, isRead, delay }
        : null,
    )
  }
  useEntryMatch(query, (match, { amounts, date, isRead }) => {
    if (touched.current.entry) return
    const [first = 0] = amounts
    const { entry: best } = match
    const isDistant = best !== null && isFar(best.entry_date, date)
    // 先頭の金額が、取引日に近い仕訳の合計と一致すれば、確かめてもらわなくてよい
    const isStrong =
      best !== null &&
      match.amount === first &&
      match.matched_by === 'TOTAL' &&
      date !== '' &&
      !isDistant
    const value = yen(best && match.amount !== null ? match.amount : first)
    if (isRead) {
      pickMoney(value)
      setUnsure((v) => ({ ...v, money: !isStrong && !found.amounts.isSure }))
    }
    if (!best) {
      if (isAutoEntry) setChosen(null)
      setMatched(match.unavailable ? { unavailable: UNAVAILABLE[match.unavailable] } : {})
      return
    }
    setChosen(best)
    setMatched({
      id: best.id,
      money: value,
      reason: `${isRead ? 'PDF の金額' : '金額'}と一致`,
      warnings: [
        ...(match.matched_by === 'LINE' ? ['仕訳の一部の額と一致'] : []),
        ...(match.other_count > 0 ? ['ほかにも同じ額の仕訳があります'] : []),
        ...(isDistant ? ['日付が離れています'] : []),
        ...(date === '' ? ['取引日が分かりません'] : []),
      ],
    })
  })
  const isDayRead = picked.day !== undefined && typedDay === picked.day
  const isMoneyRead = picked.money !== undefined && typedMoney === picked.money
  const source = entry ? '仕訳' : '入力中の内容'
  const partner =
    typedPartner ?? (entry ? onlyPartner(entry.lines.map((l) => l.partner_id)) : initialPartner)
  const reload = useReload()
  const choose = (next: Schemas['JournalEntry'] | null) => {
    touched.current.entry = true
    setQuery(null)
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
    setUnsure((v) => ({ ...v, day: false }))
    setPicked(({ money }) => (money ? { money } : {}))
    setDay(isAutoEntry ? '' : null)
  }
  const releaseMoney = () => {
    touched.current.money = true
    setUnsure((v) => ({ ...v, money: false }))
    setPicked(({ day }) => (day ? { day } : {}))
    setMoney(null)
    // 金額が合うことで選んだ仕訳なので、一緒に外す
    if (isAutoEntry) setChosen(null)
    setMatched({})
    setQuery(null)
  }
  // 金額が合うことで選んだ仕訳は、利用者が別の金額に変えたら外し、その金額で選び直す
  const changeMoney = (value: string, delay: number) => {
    touched.current.money = true
    setUnsure((v) => ({ ...v, money: false }))
    if (isAutoEntry && parseYen(value) === parseYen(matched.money ?? '')) return
    if (isAutoEntry) setChosen(null)
    setMatched({})
    rematch(value, typedDay ?? found.days.values[0] ?? '', delay)
  }
  // 毎月同じ額の支払いは、日付でしか見分けられないので、取引日を変えたら仕訳を選び直す
  const changeDay = (value: string, delay: number) => {
    touched.current.day = true
    setUnsure((v) => ({ ...v, day: false }))
    // 年を入力している途中の日付では、選ばない
    if (value !== typedDay && /^2\d{3}-/.test(value)) rematch(typedMoney ?? '', value, delay)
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
          match={matched}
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
              className={`in ${isDayRead ? 'from-pdf' : ''} ${unsure.day ? 'unsure' : ''}`}
              value={day}
              onChange={(e) => {
                const { value } = e.target
                setDay(value)
                changeDay(value, TYPING)
              }}
            />
            {!day && found.days.values.length > 0 && <Hint />}
          </Field>
          {isDayRead && <FromPdf label="取引日" onRelease={releaseDay} />}
          {unsure.day && <Unsure count={found.days.values.length} />}
          {typedDay === null && (
            <Differs text={`${source}の日付`} value={day} values={found.days.values} />
          )}
        </div>
        <div>
          <Field label="金額" error={error?.at('/amount')}>
            <input
              className={`in num ${isMoneyRead ? 'from-pdf' : ''} ${unsure.money ? 'unsure' : ''}`}
              inputMode="numeric"
              style={{ width: 110 }}
              value={money}
              onChange={(e) => {
                const { value } = e.target
                setMoney(value)
                changeMoney(value, TYPING)
              }}
            />
            {!money && found.amounts.values.length > 0 && <Hint />}
          </Field>
          {isMoneyRead && <FromPdf label="金額" onRelease={releaseMoney} />}
          {unsure.money && <Unsure count={found.amounts.values.length} />}
          {typedMoney === null && (
            <Differs
              text={`${source}の金額`}
              value={money}
              values={found.amounts.values.map(yen)}
            />
          )}
          {isMoneyRead && isAutoEntry && matched.money === money && (
            <div className="sub sm">仕訳の額と一致</div>
          )}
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
          // 確かめてほしい値は、1 回目は確かめたことにし、2 回目で外す
          const isConfirming = unsure.day && value === typedDay
          changeDay(value, 0)
          if (isConfirming) return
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
          if (value === typedMoney && !unsure.money) {
            releaseMoney()
            return
          }
          pickMoney(value)
          changeMoney(value, 0)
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

/** 欄が空でも、PDF から読んだ候補があることを示す。 */
const Hint = () => <span className="sub sm">下から選べます</span>

/** 自動で入れた値を、確かめてほしいことを示す。 */
const Unsure = ({ count }: { count: number }) => (
  <div className="unsure-note" role="status">
    {count > 1 && 'ほかの候補もあります。'}確かめてください
  </div>
)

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
