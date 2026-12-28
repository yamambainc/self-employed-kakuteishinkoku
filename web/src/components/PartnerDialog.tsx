import { useState } from 'react'
import { createPortal } from 'react-dom'

import { api, unwrap, type Schemas } from '../api/client'
import { useCommand } from '../api/hooks'
import { AccountSelect } from './selects'
import { Dialog, DialogButtons, ErrorNote } from './ui'

const OPEN_END = '9999-12-31'
const NAME_LENGTH = 100

interface NewPartner {
  /** 明細の相手の名前。名前と「明細での名前」に入れる。 */
  name: string
  account: string
}

/** 取引先の欄の横に置き、入力の途中で取引先を登録する。 */
export function AddPartner({
  name = '',
  account = '',
  onSaved,
}: Partial<NewPartner> & { onSaved: (saved: Schemas['Partner']) => void }) {
  const [isOpen, setIsOpen] = useState(false)
  return (
    <>
      <button type="button" className="link sm" onClick={() => setIsOpen(true)}>
        取引先を追加
      </button>
      {isOpen && (
        <PartnerDialog
          partner={null}
          initial={{ name, account }}
          onSaved={onSaved}
          onClose={() => setIsOpen(false)}
        />
      )}
    </>
  )
}

/** 取引先の登録と変更。 */
export function PartnerDialog({
  partner,
  initial,
  onSaved,
  onClose,
}: {
  partner: Schemas['Partner'] | null
  /** 新しい取引先の、初めの値。 */
  initial?: NewPartner
  onSaved?: (saved: Schemas['Partner']) => void
  onClose: () => void
}) {
  const [name, setName] = useState(partner?.name ?? initial?.name.slice(0, NAME_LENGTH) ?? '')
  const [address, setAddress] = useState(partner?.address ?? '')
  const [corporate, setCorporate] = useState(partner?.corporate_number ?? '')
  const [account, setAccount] = useState(partner?.default_account_code ?? initial?.account ?? '')
  const [aliases, setAliases] = useState(partner?.aliases.join('\n') ?? initial?.name ?? '')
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
  // 仕訳のフォームの中から開いても、フォームを重ねない
  return createPortal(
    <Dialog
      title={partner ? '取引先を変更' : '取引先を追加'}
      wide
      isLocked={save.isPending}
      onClose={onClose}
    >
      <form
        // 開いた画面の onChange と onSubmit に、この中の入力を伝えない
        onChange={(e) => e.stopPropagation()}
        onSubmit={(e) => {
          e.preventDefault()
          e.stopPropagation()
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
            {
              onSuccess: (saved) => {
                onSaved?.(saved)
                onClose()
              },
            },
          )
        }}
      >
        <div className="form">
          <label htmlFor="partner-name">名前</label>
          <input
            id="partner-name"
            className="in"
            required
            maxLength={NAME_LENGTH}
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
            <span className="sub sm" style={{ display: 'block' }}>
              仕訳でこの取引先を選ぶと、空の科目に入ります。
            </span>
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
        {/* 保存の途中で閉じると、登録した取引先を欄に選べない */}
        <DialogButtons pending={save.isPending} isLocked={save.isPending} onClose={onClose} />
      </form>
    </Dialog>,
    document.body,
  )
}
