import { useState } from 'react'
import { useSearchParams } from 'react-router'

import { api, unwrap, type Schemas } from '../api/client'
import {
  useAccounts,
  useBalanceConfirmations,
  useCommand,
  usePartners,
  useReportLines,
  useRules,
  useSources,
  useTaxCategories,
  useYears,
} from '../api/hooks'
import { AccountSelect, TaxCategorySelect } from '../components/selects'
import { TaxRules } from '../components/TaxRules'
import { Dialog, ErrorNote, Field, Loading, Tabs } from '../components/ui'
import { parseYen, yen } from '../format'
import { useYear } from '../year'
import { ApportionmentRules } from './Apportionment'
import { RuleForm } from './RuleForm'

type Tab = 'accounts' | 'partners' | 'rules' | 'apportionment' | 'sources' | 'tax-rules'
const OPEN_END = '9999-12-31'

export function MastersPage() {
  const [params, setParams] = useSearchParams()
  const { year } = useYear()
  const requested = params.get('tab')
  const tab: Tab =
    requested === 'partners' ||
    requested === 'rules' ||
    requested === 'apportionment' ||
    requested === 'sources' ||
    requested === 'tax-rules'
      ? requested
      : 'accounts'
  return (
    <>
      <h1>マスタ</h1>
      <Tabs
        value={tab}
        onChange={(next) => setParams({ tab: next })}
        items={[
          ['accounts', '勘定科目'],
          ['partners', '取引先'],
          ['rules', '仕訳ルール'],
          ['apportionment', '按分の割合'],
          ['sources', '取込元'],
          ['tax-rules', '税マスタ'],
        ]}
      />
      {tab === 'accounts' && <Accounts />}
      {tab === 'partners' && <Partners />}
      {tab === 'rules' && <Rules />}
      {tab === 'apportionment' && <ApportionmentRules />}
      {tab === 'sources' && <Sources />}
      {tab === 'tax-rules' && <TaxRules service="books" year={year.year} />}
    </>
  )
}

const CATEGORIES: Record<string, string> = {
  ASSET: '資産',
  LIABILITY: '負債',
  EQUITY: '資本',
  REVENUE: '収益',
  EXPENSE: '費用',
}

function Accounts() {
  const { data, error } = useAccounts()
  const { data: categories = [] } = useTaxCategories()
  const [editing, setEditing] = useState<Schemas['Account'] | 'new' | null>(null)
  return (
    <>
      <div className="row end">
        <button type="button" className="btn pri" onClick={() => setEditing('new')}>
          科目を追加
        </button>
      </div>
      <ErrorNote error={error} />
      {!data && !error && <Loading />}
      <table>
        <thead>
          <tr>
            <th>科目</th>
            <th>分類</th>
            <th>決算書の行</th>
            <th>既定の税区分</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {data?.map((a) => (
            <tr key={a.code}>
              <td>
                {a.name} {!a.is_active && <span className="tag">使わない</span>}
              </td>
              <td>{CATEGORIES[a.category]}</td>
              <td>{a.report_line_name}</td>
              <td>
                {categories.find((t) => t.code === a.default_tax_category)?.name ??
                  (a.category === 'EXPENSE' || a.category === 'REVENUE' ? (
                    <span className="sub">仕訳のときに選ぶ</span>
                  ) : (
                    ''
                  ))}
              </td>
              <td className="n">
                <button type="button" className="btn s" onClick={() => setEditing(a)}>
                  変更
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {editing && (
        <AccountDialog
          account={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
        />
      )}
    </>
  )
}

function AccountDialog({
  account,
  onClose,
}: {
  account: Schemas['Account'] | null
  onClose: () => void
}) {
  const { data: lines = [] } = useReportLines()
  const [name, setName] = useState(account?.name ?? '')
  const [line, setLine] = useState(account?.report_line ?? 'EXPENSE_EXTRA')
  const [tax, setTax] = useState(account?.default_tax_category ?? '')
  const [active, setActive] = useState(account?.is_active ?? true)
  const category = lines.find((l) => l.code === line)?.category
  const save = useCommand(
    (
      input: {
        name: string
        report_line: string
        default_tax_category: string | null
        is_active: boolean
      },
      key,
    ) => {
      if (account) {
        return unwrap(
          api.PATCH('/api/books/v1/accounts/{code}', {
            params: { path: { code: account.code } },
            body: input,
          }),
        )
      }
      const { is_active: _, ...body } = input
      // 科目の名前は変えられるので、参照に使う名前は別に作る
      const code = `user_${crypto.randomUUID().replaceAll('-', '').slice(0, 12)}`
      return unwrap(
        api.POST('/api/books/v1/accounts', {
          params: { header: key },
          body: { ...body, code },
        }),
      )
    },
  )
  return (
    <Dialog title={account ? '科目を変更' : '科目を追加'} onClose={onClose}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate(
            {
              name: name.trim(),
              report_line: line,
              default_tax_category: tax || null,
              is_active: active,
            },
            { onSuccess: onClose },
          )
        }}
      >
        <div className="form">
          <label htmlFor="account-name">名前</label>
          <input
            id="account-name"
            className="in"
            required
            maxLength={40}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <label htmlFor="account-line">決算書の行</label>
          <select
            id="account-line"
            className="in"
            value={line}
            onChange={(e) => setLine(e.target.value)}
          >
            {lines
              .filter((l) => !account || l.category === account.category)
              .map((l) => (
                <option key={l.code} value={l.code}>
                  {CATEGORIES[l.category]}：{l.name}
                </option>
              ))}
          </select>
          <span className="lb">既定の税区分</span>
          <TaxCategorySelect
            label="既定の税区分"
            empty="決めない"
            category={category}
            value={tax}
            onChange={setTax}
          />
          {account && (
            <>
              <span className="lb">利用</span>
              <label className="plain">
                <input
                  type="checkbox"
                  checked={active}
                  onChange={(e) => setActive(e.target.checked)}
                />
                新しい仕訳で選べる
              </label>
            </>
          )}
        </div>
        <ErrorNote error={save.error} />
        <DialogButtons pending={save.isPending} onClose={onClose} />
      </form>
    </Dialog>
  )
}

function DialogButtons({ pending, onClose }: { pending: boolean; onClose: () => void }) {
  return (
    <div className="row end" style={{ marginTop: 16 }}>
      <button type="button" className="btn" onClick={onClose}>
        やめる
      </button>
      <button type="submit" className="btn pri" disabled={pending}>
        保存する
      </button>
    </div>
  )
}

function Partners() {
  const { data, error } = usePartners()
  const { data: accounts = [] } = useAccounts()
  const [editing, setEditing] = useState<Schemas['Partner'] | 'new' | null>(null)
  return (
    <>
      <div className="row end">
        <button type="button" className="btn pri" onClick={() => setEditing('new')}>
          取引先を追加
        </button>
      </div>
      <ErrorNote error={error} />
      {!data && !error && <Loading />}
      {data?.length === 0 && <p className="sub">まだありません</p>}
      {data && data.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>名前</th>
              <th>明細での名前</th>
              <th>既定の科目</th>
              <th>登録番号</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {data.map((p) => (
              <tr key={p.id}>
                <td>
                  {p.name} {!p.is_active && <span className="tag">使わない</span>}
                </td>
                <td>{p.aliases.join('、')}</td>
                <td>{accounts.find((a) => a.code === p.default_account_code)?.name}</td>
                <td>{p.invoice_registrations.map((r) => r.registration_no).join('、')}</td>
                <td className="n">
                  <button type="button" className="btn s" onClick={() => setEditing(p)}>
                    変更
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {editing && (
        <PartnerDialog
          partner={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
        />
      )}
    </>
  )
}

function PartnerDialog({
  partner,
  onClose,
}: {
  partner: Schemas['Partner'] | null
  onClose: () => void
}) {
  const [name, setName] = useState(partner?.name ?? '')
  const [address, setAddress] = useState(partner?.address ?? '')
  const [corporate, setCorporate] = useState(partner?.corporate_number ?? '')
  const [account, setAccount] = useState(partner?.default_account_code ?? '')
  const [aliases, setAliases] = useState(partner?.aliases.join('\n') ?? '')
  const [registrations, setRegistrations] = useState(partner?.invoice_registrations ?? [])
  const [active, setActive] = useState(partner?.is_active ?? true)
  const save = useCommand((body: Schemas['PartnerInput'] & { is_active: boolean }, key) => {
    if (partner) {
      return unwrap(
        api.PATCH('/api/books/v1/partners/{partner_id}', {
          params: { path: { partner_id: partner.id } },
          body,
        }),
      )
    }
    const { is_active: _, ...input } = body
    return unwrap(api.POST('/api/books/v1/partners', { params: { header: key }, body: input }))
  })
  const setRegistration = (index: number, values: Partial<Schemas['InvoiceRegistration']>) =>
    setRegistrations(registrations.map((r, i) => (i === index ? { ...r, ...values } : r)))
  return (
    <Dialog title={partner ? '取引先を変更' : '取引先を追加'} wide onClose={onClose}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate(
            {
              name: name.trim(),
              address: address.trim() || null,
              corporate_number: corporate.trim() || null,
              default_account_code: account || null,
              aliases: aliases.split('\n').filter((a) => a.trim()),
              invoice_registrations: registrations,
              is_active: active,
            },
            { onSuccess: onClose },
          )
        }}
      >
        <div className="form">
          <label htmlFor="partner-name">名前</label>
          <input
            id="partner-name"
            className="in"
            required
            maxLength={100}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <label htmlFor="partner-aliases">明細での名前</label>
          <textarea
            id="partner-aliases"
            className="in"
            rows={2}
            placeholder="1 行に 1 つ"
            value={aliases}
            onChange={(e) => setAliases(e.target.value)}
          />
          <span className="lb">既定の科目</span>
          <span>
            <AccountSelect
              label="既定の科目"
              empty="決めない"
              value={account}
              onChange={setAccount}
            />
          </span>
          <label htmlFor="partner-address">住所</label>
          <input
            id="partner-address"
            className="in"
            maxLength={200}
            value={address}
            onChange={(e) => setAddress(e.target.value)}
          />
          <label htmlFor="partner-corporate">法人番号</label>
          <span>
            <input
              id="partner-corporate"
              className="in"
              placeholder="13 桁"
              pattern="[0-9]{13}"
              value={corporate}
              onChange={(e) => setCorporate(e.target.value)}
            />
          </span>
          <span className="lb">適格請求書の登録</span>
          <div>
            {registrations.map((r, i) => (
              <div key={i} className="row" style={{ marginBottom: 6 }}>
                <input
                  className="in"
                  aria-label="登録番号"
                  placeholder="T と 13 桁"
                  pattern="T[0-9]{13}"
                  required
                  value={r.registration_no}
                  onChange={(e) => setRegistration(i, { registration_no: e.target.value })}
                />
                <input
                  type="date"
                  className="in"
                  aria-label="登録日"
                  required
                  value={r.valid_from}
                  onChange={(e) => setRegistration(i, { valid_from: e.target.value })}
                />
                <span className="sub">〜</span>
                <input
                  type="date"
                  className="in"
                  aria-label="登録の終わり"
                  value={r.valid_to === OPEN_END ? '' : r.valid_to}
                  onChange={(e) => setRegistration(i, { valid_to: e.target.value || OPEN_END })}
                />
                <button
                  type="button"
                  className="link sm"
                  onClick={() => setRegistrations(registrations.filter((_, n) => n !== i))}
                >
                  消す
                </button>
              </div>
            ))}
            <button
              type="button"
              className="btn s"
              onClick={() =>
                setRegistrations([
                  ...registrations,
                  { registration_no: '', valid_from: '2023-10-01', valid_to: OPEN_END },
                ])
              }
            >
              登録番号を追加
            </button>
          </div>
          {partner && (
            <>
              <span className="lb">利用</span>
              <label className="plain">
                <input
                  type="checkbox"
                  checked={active}
                  onChange={(e) => setActive(e.target.checked)}
                />
                新しい仕訳で選べる
              </label>
            </>
          )}
        </div>
        <ErrorNote error={save.error} />
        <DialogButtons pending={save.isPending} onClose={onClose} />
      </form>
    </Dialog>
  )
}

function Rules() {
  const { data, error } = useRules()
  const { data: accounts = [] } = useAccounts()
  const [editing, setEditing] = useState<Schemas['PostingRule'] | 'new' | null>(null)
  const toggle = useCommand((input: { id: string; is_active: boolean }) =>
    unwrap(
      api.PATCH('/api/books/v1/posting-rules/{rule_id}', {
        params: { path: { rule_id: input.id } },
        body: { is_active: input.is_active },
      }),
    ),
  )
  return (
    <>
      <div className="row end">
        <button type="button" className="btn pri" onClick={() => setEditing('new')}>
          ルールを追加
        </button>
      </div>
      <ErrorNote error={error ?? toggle.error} />
      {!data && !error && <Loading />}
      {data?.length === 0 && (
        <p className="sub">まだありません。取引の仕訳の画面からも作れます。</p>
      )}
      {data && data.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>ルール</th>
              <th>相手の名前</th>
              <th>金額</th>
              <th>科目</th>
              <th>確定</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {data.map((r) => (
              <tr key={r.id}>
                <td>
                  {r.name} {!r.is_active && <span className="tag">止めている</span>}
                </td>
                <td>{r.counterparty_pattern}</td>
                <td>
                  {(r.min_amount ?? r.max_amount) &&
                    `${r.min_amount ? yen(r.min_amount) : ''} 〜 ${r.max_amount ? yen(r.max_amount) : ''}`}
                </td>
                <td>{accounts.find((a) => a.code === r.account_code)?.name}</td>
                <td>
                  {r.auto_post ? (
                    <span className="tag ac">自動</span>
                  ) : (
                    <span className="sub">候補だけ</span>
                  )}
                </td>
                <td className="n">
                  <button
                    type="button"
                    className="btn s"
                    disabled={toggle.isPending}
                    onClick={() => toggle.mutate({ id: r.id, is_active: !r.is_active })}
                  >
                    {r.is_active ? '止める' : '再開する'}
                  </button>{' '}
                  <button type="button" className="btn s" onClick={() => setEditing(r)}>
                    変更
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {editing && (
        <Dialog
          title={editing === 'new' ? '仕訳ルールを作る' : '仕訳ルールを変更'}
          onClose={() => setEditing(null)}
        >
          {editing === 'new' ? (
            <RuleForm
              initial={{}}
              onDone={() => setEditing(null)}
              onCancel={() => setEditing(null)}
            />
          ) : (
            <EditRule rule={editing} onClose={() => setEditing(null)} />
          )}
        </Dialog>
      )}
    </>
  )
}

function EditRule({ rule, onClose }: { rule: Schemas['PostingRule']; onClose: () => void }) {
  const { id, ...initial } = rule
  return <RuleForm id={id} initial={initial} onDone={onClose} onCancel={onClose} />
}

function Sources() {
  const { data, error } = useSources()
  const [editing, setEditing] = useState<Schemas['ImportSource'] | null>(null)
  const [balance, setBalance] = useState<Schemas['ImportSource'] | null>(null)
  return (
    <>
      <ErrorNote error={error} />
      {!data && !error && <Loading />}
      {data?.length === 0 && (
        <p className="sub">まだありません。最初の明細を取り込むときに登録します。</p>
      )}
      {data && data.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>名前</th>
              <th>口座番号</th>
              <th>性質</th>
              <th>科目</th>
              <th>取引を作り始める日</th>
              <th>明細の無い期間</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {data.map((s) => (
              <tr key={s.id}>
                <td>{s.name}</td>
                <td>{s.account_label && `下 3 桁 ${s.account_label}`}</td>
                <td>{s.nature === 'LEDGER' ? '口座やカード' : '利用明細'}</td>
                <td>
                  {s.ledger_account_name ?? data.find((p) => p.id === s.parent_source_id)?.name}
                </td>
                <td>{s.booking_started_on}</td>
                <td>
                  {s.missing_periods.map((p) => (
                    <div key={p.from}>
                      {p.from} 〜 {p.to}
                    </div>
                  ))}
                </td>
                <td className="n">
                  {s.nature === 'LEDGER' && (
                    <button type="button" className="btn s" onClick={() => setBalance(s)}>
                      残高の確認
                    </button>
                  )}{' '}
                  <button type="button" className="btn s" onClick={() => setEditing(s)}>
                    変更
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {editing && <SourceDialog source={editing} onClose={() => setEditing(null)} />}
      {balance && <BalanceDialog source={balance} onClose={() => setBalance(null)} />}
    </>
  )
}

function SourceDialog({
  source,
  onClose,
}: {
  source: Schemas['ImportSource']
  onClose: () => void
}) {
  const [name, setName] = useState(source.name)
  const [start, setStart] = useState(source.booking_started_on ?? '')
  const [opened, setOpened] = useState(source.opened_on ?? '')
  const [closed, setClosed] = useState(source.closed_on ?? '')
  const { data: accounts = [] } = useAccounts()
  const { data: years } = useYears()
  const isCard =
    accounts.find((a) => a.code === source.ledger_account_code)?.category === 'LIABILITY'
  const save = useCommand((body: Schemas['ImportSourcePatch']) =>
    unwrap(
      api.PATCH('/api/books/v1/import-sources/{source_id}', {
        params: { path: { source_id: source.id } },
        body,
      }),
    ),
  )
  return (
    <Dialog title="取込元を変更" onClose={onClose}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate(
            {
              name: name.trim(),
              opened_on: opened || null,
              closed_on: closed || null,
              ...(start !== (source.booking_started_on ?? '') && { booking_started_on: start }),
            },
            { onSuccess: onClose },
          )
        }}
      >
        <Field label="名前">
          <input
            className="in"
            required
            maxLength={60}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <div className="row" style={{ marginTop: 10 }}>
          {source.nature === 'LEDGER' && (
            <Field label="取引を作り始める日">
              <input
                type="date"
                className="in"
                required
                disabled={!isCard}
                min={years?.items[0]?.book_start_date}
                max={source.has_imports ? (source.booking_started_on ?? '') : undefined}
                value={start}
                onChange={(e) => setStart(e.target.value)}
              />
            </Field>
          )}
          <Field label="使い始めた日">
            <input
              type="date"
              className="in"
              value={opened}
              onChange={(e) => setOpened(e.target.value)}
            />
          </Field>
          <Field label="使い終えた日">
            <input
              type="date"
              className="in"
              value={closed}
              onChange={(e) => setClosed(e.target.value)}
            />
          </Field>
        </div>
        {isCard && source.has_imports && (
          <p className="sub sm">
            取引を作り始める日は、早めることだけができます。早めると、その日以後の明細の取引を作ります。
          </p>
        )}
        <p className="sub sm">使い始めた日と使い終えた日は、明細の無い期間の判定に使います。</p>
        <ErrorNote error={save.error} />
        <DialogButtons pending={save.isPending} onClose={onClose} />
      </form>
    </Dialog>
  )
}

/** 残高が載っていない明細の口座やカードで、利用者が確かめた残高を登録する。 */
function BalanceDialog({
  source,
  onClose,
}: {
  source: Schemas['ImportSource']
  onClose: () => void
}) {
  const { year } = useYear()
  const { data = [], error } = useBalanceConfirmations(source.id)
  const [from, setFrom] = useState(`${year.year}-01-01`)
  const [day, setDay] = useState(`${year.year}-12-31`)
  const [amount, setAmount] = useState('')
  const parsed = parseYen(amount)
  const save = useCommand((body: Schemas['BalanceConfirmationInput'], key) =>
    unwrap(
      api.POST('/api/books/v1/import-sources/{source_id}/balance-confirmations', {
        params: { path: { source_id: source.id }, header: key },
        body,
      }),
    ),
  )
  return (
    <Dialog title={`${source.name}の残高の確認`} onClose={onClose}>
      <p className="sub sm">
        明細に残高が載っていない口座やカードの、年末の残高を登録します。残高が載っている口座では、年末までの明細があれば要りません。カードでは、その日までに使って、まだ引き落とされていない額を入れます。
      </p>
      <ErrorNote error={error} />
      {data.length > 0 && (
        <table>
          <tbody>
            {data.map((b) => (
              <tr key={b.id}>
                <td>
                  {b.covered_from} から {b.as_of}
                </td>
                <td className="n">{yen(b.amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (parsed !== null)
            save.mutate({ covered_from: from, as_of: day, amount: parsed }, { onSuccess: onClose })
        }}
      >
        <div className="row">
          <Field label="明細をすべて取り込んだ期間の始まり">
            <input
              type="date"
              className="in"
              required
              value={from}
              onChange={(e) => setFrom(e.target.value)}
            />
          </Field>
          <Field label="残高の日">
            <input
              type="date"
              className="in"
              required
              value={day}
              onChange={(e) => setDay(e.target.value)}
            />
          </Field>
          <Field label="残高">
            <input
              className="in num"
              inputMode="numeric"
              required
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
          </Field>
        </div>
        <ErrorNote error={save.error} />
        <DialogButtons pending={save.isPending || parsed === null} onClose={onClose} />
      </form>
    </Dialog>
  )
}
