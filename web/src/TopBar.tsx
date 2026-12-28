import { useState } from 'react'
import { NavLink } from 'react-router'

import { BackupDialog } from './Backup'
import { MonthlyBackupNotice } from './components/BackupNotice'
import { BrokenDocumentsNotice } from './components/BrokenDocuments'

/** 決算と申告の切替、年分、バックアップと、その失敗の知らせ。どちらの画面にも出す。 */
export function TopBar({
  years,
  year,
  onChange,
}: {
  years: number[]
  year: number | undefined
  onChange: (year: number) => void
}) {
  const [backup, setBackup] = useState(false)
  return (
    <>
      <header className="top">
        <b>確定申告ツール</b>
        <nav className="seg" aria-label="決算と申告の切替">
          <NavLink to="/books">決算</NavLink>
          <NavLink to="/filing">申告</NavLink>
        </nav>
        {year !== undefined && (
          <label className="row">
            年分
            <select className="in" value={year} onChange={(e) => onChange(Number(e.target.value))}>
              {years.map((y) => (
                <option key={y}>{y}</option>
              ))}
            </select>
          </label>
        )}
        <span className="grow" />
        <button type="button" className="btn s" onClick={() => setBackup(true)}>
          バックアップ
        </button>
        {backup && <BackupDialog onClose={() => setBackup(false)} />}
      </header>
      <MonthlyBackupNotice service="books" />
      <MonthlyBackupNotice service="filing" />
      <BrokenDocumentsNotice service="books" />
      <BrokenDocumentsNotice service="filing" />
    </>
  )
}
