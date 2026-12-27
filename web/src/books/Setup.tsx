import { useState } from 'react'

import { api, unwrap, type Schemas } from '../api/client'
import { useCommand } from '../api/hooks'
import { ErrorNote } from '../components/ui'
import { INITIAL, ReturnType, SettingsFields } from './SettingsForm'
import { answeredSettings, NO_ANSWERS, TaxQuestions, useAnsweredStatus } from './TaxQuestions'

/** 最初の年分を作る画面。 */
export function SetupPage() {
  const thisYear = new Date().getFullYear()
  const [year, setYear] = useState(thisYear)
  const [opening, setOpening] = useState(false)
  const [start, setStart] = useState('')
  const [settings, setSettings] = useState(INITIAL)
  const [answers, setAnswers] = useState(NO_ANSWERS)
  // すべての項目を自分で選ぶ
  const [isManual, setIsManual] = useState(false)
  const status = useAnsweredStatus(year, settings, answers)
  const answered = answeredSettings(settings, answers, status.data)
  const create = useCommand((input: Schemas['YearInput'], key) =>
    unwrap(api.POST('/api/books/v1/fiscal-years', { params: { header: key }, body: input })),
  )
  const years = [thisYear - 1, thisYear, thisYear + 1].filter((y) => y >= 2025)
  return (
    <div style={{ maxWidth: 820, margin: '0 auto' }}>
      <h1>最初の年分を作る</h1>
      <p className="sub">帳簿を付け始める年を選びます。後の年分は、この設定を写して作ります。</p>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          create.mutate({
            year,
            settings: isManual ? settings : answered,
            is_opening_year: opening,
            book_start_date: opening && start ? start : `${year}-01-01`,
          })
        }}
      >
        <div className="form">
          <label htmlFor="setup-year">年分</label>
          <span>
            <select
              id="setup-year"
              className="in"
              value={year}
              onChange={(e) => {
                setYear(Number(e.target.value))
                setSettings({
                  ...settings,
                  taxable_from: null,
                  consumption_tax_method: 'EXEMPT',
                  consumption_tax_special_code: null,
                })
              }}
            >
              {years.map((y) => (
                <option key={y}>{y}</option>
              ))}
            </select>
          </span>
          <span className="lb">開業</span>
          <span className="row">
            <label className="plain">
              <input
                type="checkbox"
                checked={opening}
                onChange={(e) => setOpening(e.target.checked)}
              />
              この年に開業した
            </label>
            {opening && (
              <input
                type="date"
                className="in"
                aria-label="開業日"
                required
                min={`${year}-01-01`}
                max={`${year}-12-31`}
                value={start}
                onChange={(e) => setStart(e.target.value)}
              />
            )}
          </span>
          {isManual ? (
            <SettingsFields value={settings} year={year} onChange={setSettings} />
          ) : (
            <ReturnType
              value={settings}
              onChange={(values) => setSettings({ ...settings, ...values })}
            >
              <span className="sub sm">税務署から青色申告の承認を受けた人は青色</span>
            </ReturnType>
          )}
        </div>
        {!isManual && (
          <>
            <TaxQuestions
              year={year}
              value={settings}
              answers={answers}
              onChange={setSettings}
              onAnswer={setAnswers}
            />
            <p className="sub sm">
              消費税は税込経理で始めます。税抜経理にするか、答えと違う設定にするときは、
              <button
                type="button"
                className="link"
                onClick={() => {
                  setSettings(answered)
                  setIsManual(true)
                }}
              >
                すべての項目を自分で選びます
              </button>
              。後から「年分の決算」でも変えられます。
            </p>
          </>
        )}
        <ErrorNote error={create.error} />
        <div className="row end" style={{ marginTop: 16 }}>
          <button
            type="submit"
            className="btn pri"
            disabled={create.isPending || (!isManual && (!status.data || status.isPlaceholderData))}
          >
            {year} 年分を作る
          </button>
        </div>
      </form>
    </div>
  )
}
