import { Link } from 'react-router'

import { filingApi, unwrap, type FilingSchemas } from '../api/client'
import { useCommand } from '../api/hooks'
import { ErrorNote } from '../components/ui'
import { settingNames } from './Closing'
import { Questions } from './Confirmations'
import { useFiling } from './context'
import { isSettingQuestion, type Tab } from './Year'

type Settings = FilingSchemas['YearSettings']
type Kind = NonNullable<Settings['income_kinds']>[number]

export const INCOME_KINDS: [Kind, string][] = [
  ['SALARY', '給与'],
  ['PUBLIC_PENSION', '雑（年金）'],
  ['MISC_BUSINESS', '雑（業務）'],
  ['MISC_OTHER', '雑（その他）'],
  ['DIVIDEND', '配当'],
  ['INTEREST', '利子'],
  ['OCCASIONAL', '一時'],
  ['REAL_ESTATE', '不動産'],
  ['TRANSFER', '総合課税の譲渡'],
  ['LISTED_STOCK', '上場株式等の譲渡'],
  ['LISTED_DIVIDEND', '上場株式等の配当'],
  ['FUTURES', '先物取引'],
  ['GENERAL_STOCK', '一般株式等の譲渡'],
]

export function SettingsTab({ go }: { go: (tab: Tab) => void }) {
  const { year, isOpen, status } = useFiling()
  const save = useCommand((body: Settings) =>
    unwrap(
      filingApi.PUT('/api/filing/v1/filing-years/{year}/settings', {
        params: { path: { year: year.year } },
        body,
      }),
    ),
  )
  const settings = year.settings
  const kinds = settings.income_kinds
  const imported = status?.imported
  const disabled = !isOpen || save.isPending
  return (
    <>
      <div className="form">
        <span className="lb">決算の設定</span>
        <span className="row">
          {imported ? (
            settingNames(imported)
          ) : (
            <span className="sub">決算を取り込んでいません</span>
          )}
          <Link to={`/books/years/${year.year}?tab=settings`}>決算の画面で変更</Link>
        </span>
        <label htmlFor="electronic-books">電子帳簿</label>
        <span>
          <select
            id="electronic-books"
            className="in"
            value={settings.electronic_books}
            disabled={disabled}
            onChange={(e) =>
              save.mutate({
                ...settings,
                electronic_books: e.target.value as NonNullable<Settings['electronic_books']>,
              })
            }
          >
            <option value="NONE">届け出ていない</option>
            <option value="SUPERIOR">優良な電子帳簿</option>
            <option value="SEAMLESS">デジタルシームレス保存</option>
          </select>
        </span>
      </div>
      {imported?.return_type === 'WHITE' && settings.electronic_books !== 'NONE' && (
        <div className="note wa">決算が白色なので、電子帳簿の設定は控除の額に影響しません。</div>
      )}
      <Questions title="確認が要ること" only={isSettingQuestion} />
      <h2>事業以外の所得</h2>
      <p className="sub">
        その年にあるものを選びます。選んだ種類の入力欄が、次の「申告情報」に出ます。
      </p>
      <div className="checks" role="group" aria-label="事業以外の所得">
        {INCOME_KINDS.map(([kind, label]) => (
          <label key={kind} className="plain">
            <input
              type="checkbox"
              checked={kinds.includes(kind)}
              disabled={disabled}
              onChange={(e) =>
                save.mutate({
                  ...settings,
                  income_kinds: e.target.checked
                    ? [...kinds, kind]
                    : kinds.filter((x) => x !== kind),
                })
              }
            />
            {label}
          </label>
        ))}
      </div>
      <ErrorNote error={save.error} />
      {kinds.length === 0 && (
        <div className="note in2">何も選んでいません。事業所得だけで申告します。</div>
      )}
      <div className="row end" style={{ marginTop: 16 }}>
        <button type="button" className="btn pri" onClick={() => go('inputs')}>
          申告情報へ
        </button>
      </div>
    </>
  )
}
