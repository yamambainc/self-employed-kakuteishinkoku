import { createContext, use } from 'react'

import type { Schemas } from './api/client'

/** 選んだ年分。すべての画面に効く。 */
export interface YearState {
  year: Schemas['FiscalYear']
  /** 帳簿の最初の年分。選んだ年分には関係しない。 */
  firstYear: number
  isOpen: boolean
  setYear: (year: number) => void
}

export const YearContext = createContext<YearState | null>(null)

export function useYear(): YearState {
  const value = use(YearContext)
  if (!value) throw new Error('YearContext の外で使っています')
  return value
}

const STORED = 'kakuteishinkoku.year'

/** 選んだ年分は、決算と申告の両方の画面で使う。 */
export function storedYear(): number | null {
  return Number(localStorage.getItem(STORED)) || null
}

export function storeYear(value: number): void {
  localStorage.setItem(STORED, String(value))
}
