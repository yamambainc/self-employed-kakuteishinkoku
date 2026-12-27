import { createContext, use } from 'react'

import type { Schemas } from './api/client'

/** 選んだ年分。すべての画面に効く。 */
export interface YearState {
  year: Schemas['FiscalYear']
  isOpen: boolean
  setYear: (year: number) => void
}

export const YearContext = createContext<YearState | null>(null)

export function useYear(): YearState {
  const value = use(YearContext)
  if (!value) throw new Error('YearContext の外で使っています')
  return value
}
