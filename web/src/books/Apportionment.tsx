import { useState } from 'react'

import { api, unwrap, type Schemas } from '../api/client'
import { useApportionmentRules, useCommand } from '../api/hooks'
import { AccountSelect, PartnerSelect } from '../components/selects'
import { Dialog, ErrorNote, Field, Loading } from '../components/ui'
import { parseRatio, percent } from '../format'

type Rule = Schemas['ApportionmentRule']
const OPEN_END = '9999-12-31'
const TIMINGS = { YEAR_END: '決算のとき', ENTRY: '支払いのとき' }

/** 事業と家事の両方に使う支出の、事業の割合。 */
export function ApportionmentRules() {
  const { data, error } = useApportionmentRules()
  const [editing, setEditing] = useState<Rule | 'new' | null>(null)
  return (
    <>
      <div className="row">
        <p className="sub">家賃や通信費など、事業と家事の両方に使う支出の、事業で使う割合です。</p>
        <span className="grow" />
        <button type="button" className="btn pri" onClick={() => setEditing('new')}>
          割合を追加
        </button>
      </div>
      <ErrorNote error={error} />
      {!data && !error && <Loading />}
      {data?.length === 0 && <p className="sub">まだありません。</p>}
      {data && data.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>科目</th>
              <th>取引先</th>
              <th className="n">事業の割合</th>
              <th>分けるとき</th>
              <th>割合の根拠</th>
              <th>適用期間</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {data.map((r) => (
              <tr key={r.id}>
                <td>{r.account_name}</td>
                <td>{r.partner_name ?? 'すべて'}</td>
                <td className="n">{percent(r)}</td>
                <td>{TIMINGS[r.timing]}</td>
                <td>{r.basis_note}</td>
                <td>
                  {r.valid_from} 〜 {r.valid_to !== OPEN_END && r.valid_to}
                </td>
                <td className="n">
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
        <RuleDialog rule={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />
      )}
    </>
  )
}

function RuleDialog({ rule, onClose }: { rule: Rule | null; onClose: () => void }) {
  const [account, setAccount] = useState(rule?.account_code ?? '')
  const [partner, setPartner] = useState(rule?.partner_id ?? '')
  const [ratio, setRatio] = useState(rule ? percent(rule) : '')
  const [timing, setTiming] = useState<Rule['timing']>(rule?.timing ?? 'YEAR_END')
  const [note, setNote] = useState(rule?.basis_note ?? '')
  const [from, setFrom] = useState(rule?.valid_from ?? '')
  const [to, setTo] = useState(rule && rule.valid_to !== OPEN_END ? rule.valid_to : '')
  const parsed = parseRatio(ratio)
  const save = useCommand((_: null, key) => {
    const body = {
      ...(parsed ?? { business_num: 0, business_den: 1 }),
      timing,
      basis_note: note.trim(),
      valid_from: from,
      valid_to: to || OPEN_END,
    }
    return unwrap(
      rule
        ? api.PATCH('/api/books/v1/apportionment-rules/{rule_id}', {
            params: { path: { rule_id: rule.id } },
            body,
          })
        : api.POST('/api/books/v1/apportionment-rules', {
            params: { header: key },
            body: { ...body, account_code: account, partner_id: partner || null },
          }),
    )
  })
  return (
    <Dialog title={rule ? '按分の割合を変更' : '按分の割合を追加'} onClose={onClose}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (parsed) save.mutate(null, { onSuccess: onClose })
        }}
      >
        {!rule && (
          <div className="row">
            <Field label="科目">
              <AccountSelect
                label="按分する科目"
                categories={['EXPENSE']}
                value={account}
                onChange={setAccount}
              />
            </Field>
            <Field label="取引先">
              <PartnerSelect
                label="按分する取引先"
                empty="すべて"
                value={partner}
                onChange={setPartner}
              />
            </Field>
          </div>
        )}
        <Field label="事業で使う割合（80% や 5/12 の形）">
          <input
            className="in num"
            required
            value={ratio}
            aria-invalid={ratio !== '' && !parsed}
            onChange={(e) => setRatio(e.target.value)}
          />
        </Field>
        <Field label="割合の根拠">
          <input
            className="in"
            required
            maxLength={400}
            placeholder="使う時間、床面積など"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </Field>
        <Field label="分けるとき">
          <select
            className="in"
            value={timing}
            onChange={(e) => setTiming(e.target.value as Rule['timing'])}
          >
            <option value="YEAR_END">決算のとき、1 年分をまとめて分ける</option>
            <option value="ENTRY">支払いの仕訳のときに分ける</option>
          </select>
        </Field>
        <div className="row">
          <Field label="始まりの日">
            <input
              type="date"
              className="in"
              required
              value={from}
              onChange={(e) => setFrom(e.target.value)}
            />
          </Field>
          <Field label="終わりの日（無ければ空）">
            <input
              type="date"
              className="in"
              min={from}
              value={to}
              onChange={(e) => setTo(e.target.value)}
            />
          </Field>
        </div>
        <p className="sub sm">
          割合が変わったら、今の割合に終わりの日を入れて、新しい割合を追加します。
        </p>
        <ErrorNote error={save.error} />
        <div className="row end" style={{ marginTop: 14 }}>
          <button type="button" className="btn" onClick={onClose}>
            やめる
          </button>
          <button
            type="submit"
            className="btn pri"
            disabled={!parsed || (!rule && !account) || save.isPending}
          >
            保存する
          </button>
        </div>
      </form>
    </Dialog>
  )
}
