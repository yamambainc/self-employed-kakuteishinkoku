import { useEffect, useId, useLayoutEffect, useRef, type ReactNode } from 'react'

import { toApiError } from '../api/client'

/** 画面の入力欄に出せないエラー。 */
export function ErrorNote({
  error,
  hide = [],
  inline,
}: {
  error: unknown
  hide?: string[]
  /** 入力欄のそばに出している誤り。すべてこれに当たれば、ここには何も出さない。 */
  inline?: RegExp
}) {
  if (!error) return null
  const { body } = toApiError(error)
  if (inline && body.errors.length > 0 && body.errors.every((e) => inline.test(e.pointer)))
    return null
  const items = body.errors.filter((e) => !hide.includes(e.pointer) && !inline?.test(e.pointer))
  const dates = Array.isArray(body.dates) ? (body.dates as string[]) : []
  return (
    <div className="note bad" role="alert">
      <b>{body.title}</b>
      {(items.length > 0 || dates.length > 0) && (
        <ul>
          {items.map((e) => (
            <li key={e.pointer + e.detail}>
              {rowName(e.pointer)}
              {e.detail}
            </li>
          ))}
          {dates.map((d) => (
            <li key={d}>{d}</li>
          ))}
        </ul>
      )}
    </div>
  )
}

function rowName(pointer: string): string {
  const row = /^\/rows\/(\d+)$/.exec(pointer)
  return row ? `${row[1] ?? ''} 行目：` : ''
}

export function Field({
  label,
  error,
  children,
}: {
  label: string
  error?: string | undefined
  children: ReactNode
}) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
      {error && <span className="err">{error}</span>}
    </label>
  )
}

export function Dialog({
  title,
  onClose,
  wide = false,
  isLocked = false,
  children,
}: {
  title: string
  onClose: () => void
  wide?: boolean
  /** 保存の途中などで、閉じられないようにする。 */
  isLocked?: boolean
  children: ReactNode
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const id = useId()
  // 要素が消える前に閉じて、開く前の位置に戻す
  useLayoutEffect(() => {
    const dialog = ref.current
    dialog?.showModal()
    return () => dialog?.close()
  }, [])
  // Esc を続けて押すと、ブラウザは cancel を止めても、下に重なったダイアログまで閉じる。
  // 入力の位置がダイアログの外にあっても止められるように、document で受ける
  useEffect(() => {
    if (!isLocked) return
    const stop = (e: KeyboardEvent) => {
      if (e.key === 'Escape') e.preventDefault()
    }
    document.addEventListener('keydown', stop, true)
    return () => document.removeEventListener('keydown', stop, true)
  }, [isLocked])
  return (
    <dialog
      ref={ref}
      className={wide ? 'wide' : ''}
      aria-labelledby={id}
      onCancel={(e) => {
        // 上に重ねたダイアログの cancel も、React が部品の親に伝える
        if (e.target !== e.currentTarget) return
        e.preventDefault()
        if (!isLocked) onClose()
      }}
      // 中の Enter で、後ろの画面の操作が動かないようにする
      onKeyDown={(e) => e.stopPropagation()}
    >
      <h2 id={id}>{title}</h2>
      {children}
    </dialog>
  )
}

/** 保存のフォームの、終わりのボタン。 */
export function DialogButtons({
  pending,
  isLocked = false,
  onClose,
}: {
  pending: boolean
  isLocked?: boolean
  onClose: () => void
}) {
  return (
    <div className="row end" style={{ marginTop: 16 }}>
      <button type="button" className="btn" disabled={isLocked} onClick={onClose}>
        やめる
      </button>
      <button type="submit" className="btn pri" disabled={pending}>
        保存する
      </button>
    </div>
  )
}

export function Tabs<T extends string>({
  value,
  items,
  onChange,
}: {
  value: T
  items: [T, string][]
  onChange: (value: T) => void
}) {
  return (
    <div className="tabs" role="tablist">
      {items.map(([key, label]) => (
        <button
          key={key}
          type="button"
          role="tab"
          aria-selected={key === value}
          onClick={() => onChange(key)}
        >
          {label}
        </button>
      ))}
    </div>
  )
}

/** 端の日が空なら、その側を絞り込まない。 */
export function DateRange({
  label,
  from,
  to,
  onChange,
}: {
  label: string
  from: string
  to: string
  onChange: (from: string, to: string) => void
}) {
  return (
    <>
      <span className="lb">{label}</span>
      <input
        type="date"
        className="in"
        aria-label={`${label}の始まり`}
        value={from}
        onChange={(e) => onChange(e.target.value, to)}
      />
      <span className="sub">〜</span>
      <input
        type="date"
        className="in"
        aria-label={`${label}の終わり`}
        value={to}
        onChange={(e) => onChange(from, e.target.value)}
      />
    </>
  )
}

export function Loading() {
  return <p className="sub">読み込んでいます</p>
}
