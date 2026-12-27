import { useSearchParams } from 'react-router'

import {
  useCalculation,
  useFilingConfirmations,
  useFilingInputs,
  useFinalizationCheck,
} from '../api/filing-hooks'
import { CalculationTab } from './Calculation'
import { ClosingTab } from './Closing'
import { isLatest, useFiling } from './context'
import { FinalizeTab } from './Finalize'
import { InputsTab } from './Inputs'
import { SettingsTab } from './Settings'

const TABS = [
  ['closing', '1 決算'],
  ['settings', '2 設定'],
  ['inputs', '3 申告情報'],
  ['calculation', '4 計算の確認'],
  ['finalize', '5 確定と書類'],
] as const
export type Tab = (typeof TABS)[number][0]

/** 設定の段階で答える確認。ほかは、申告情報の段階で答える。 */
export const isSettingQuestion = (code: string): boolean =>
  code.startsWith('ELECTRONIC') || code === 'COPIED_SETTINGS'

export function FilingYearPage() {
  const { year, status } = useFiling()
  const [params, setParams] = useSearchParams()
  const tab = TABS.find(([key]) => key === params.get('tab'))?.[0] ?? 'closing'
  const done = useDone()
  const go = (next: Tab) => {
    setParams({ tab: next })
    window.scrollTo(0, 0)
  }
  const imported = status?.imported
  return (
    <>
      <h1>{year.year} 年分の申告</h1>
      <div className="tabs" role="tablist">
        {TABS.map(([key, label]) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={key === tab}
            onClick={() => go(key)}
          >
            {label}
            {done[key] && <span className="done">済</span>}
          </button>
        ))}
      </div>
      {imported?.kind === 'TRIAL' && (
        <div className="note wa">
          <b>試算を使っています。</b>締める前の帳簿から作った見込みで、申告の確定には使えません。
          {imported.trial_notes.length > 0 && (
            <ul>
              {imported.trial_notes.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {year.state === 'FINALIZED' && tab !== 'finalize' && (
        <div className="note in2">
          確定した申告です。直すときは、「5 確定と書類」で確定を解除してください。
        </div>
      )}
      {tab === 'closing' && <ClosingTab go={go} />}
      {tab === 'settings' && <SettingsTab go={go} />}
      {tab === 'inputs' && <InputsTab go={go} />}
      {tab === 'calculation' && <CalculationTab go={go} />}
      {tab === 'finalize' && <FinalizeTab />}
    </>
  )
}

/** 済んだ段階。 */
function useDone(): Record<Tab, boolean> {
  const { year, status, isOpen } = useFiling()
  const { data: questions } = useFilingConfirmations(year.year)
  const { data: inputs } = useFilingInputs(year.year)
  const calculation = useCalculation(year.year)
  const check = useFinalizationCheck(year.year, isOpen)
  const answered = (isSetting: boolean) =>
    questions?.every((x) => isSettingQuestion(x.code) !== isSetting || !x.is_blocking) ?? false
  const closing = isLatest(status?.status) || !isOpen
  const settings = answered(true) && year.active_import_id !== null
  const filled =
    answered(false) && (inputs?.items.some((x) => x.input.type === 'TAXPAYER') ?? false)
  return {
    closing,
    settings,
    inputs: filled,
    calculation:
      !isOpen ||
      (!calculation.isError && filled && settings && (check.data?.can_finalize ?? false)),
    finalize: !isOpen,
  }
}
