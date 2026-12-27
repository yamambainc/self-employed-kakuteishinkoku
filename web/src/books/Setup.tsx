import { useState } from 'react'

import { api, unwrap, type Schemas } from '../api/client'
import { useCommand } from '../api/hooks'
import { ErrorNote } from '../components/ui'
import { INITIAL, SettingsFields } from './SettingsForm'

/** 最初の年分を作る画面。 */
export function SetupPage() {
  const thisYear = new Date().getFullYear()
  const [year, setYear] = useState(thisYear)
  const [opening, setOpening] = useState(false)
  const [start, setStart] = useState('')
  const [settings, setSettings] = useState(INITIAL)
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
            settings,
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
                setSettings({ ...settings, taxable_from: null, consumption_tax_method: 'EXEMPT' })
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
          <SettingsFields value={settings} year={year} onChange={setSettings} />
        </div>
        <ErrorNote error={create.error} />
        <div className="row end" style={{ marginTop: 16 }}>
          <button type="submit" className="btn pri" disabled={create.isPending}>
            {year} 年分を作る
          </button>
        </div>
      </form>
    </div>
  )
}
