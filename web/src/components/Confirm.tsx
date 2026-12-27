import { useState, type ReactNode } from 'react'

import { Dialog } from './ui'

/** 元に戻せない削除を、消える内容を示して確かめる。 */
export function ConfirmButton({
  label,
  name,
  children,
  disabled,
  className = 'btn s',
  onConfirm,
}: {
  label: string
  /** ボタンの読み上げの名前。同じ文字のボタンが並ぶときに使う。 */
  name?: string
  /** 消える内容。 */
  children: ReactNode
  disabled: boolean
  className?: string
  onConfirm: () => void
}) {
  const [isOpen, setIsOpen] = useState(false)
  return (
    <>
      <button
        type="button"
        className={className}
        aria-label={name}
        disabled={disabled}
        onClick={() => setIsOpen(true)}
      >
        {label}
      </button>
      {isOpen && (
        <Dialog title="削除しますか" onClose={() => setIsOpen(false)}>
          <div style={{ textAlign: 'left' }}>{children}</div>
          <p className="sub">削除すると、元に戻せません。要るときは、入力し直します。</p>
          <div className="row end" style={{ marginTop: 14 }}>
            <button type="button" className="btn" onClick={() => setIsOpen(false)}>
              やめる
            </button>
            <button
              type="button"
              className="btn pri"
              onClick={() => {
                setIsOpen(false)
                onConfirm()
              }}
            >
              削除する
            </button>
          </div>
        </Dialog>
      )}
    </>
  )
}
