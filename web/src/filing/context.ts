import { createContext, use } from 'react'

import type { FilingSchemas } from '../api/client'
import type { ClosingState } from '../api/filing-hooks'

/** 開いている年分の申告。 */
export interface FilingState {
  year: FilingSchemas['FilingYear']
  isOpen: boolean
  /** 照合の結果。読み込む間は undefined。 */
  status: FilingSchemas['ClosingStatus'] | undefined
}

export const FilingContext = createContext<FilingState | null>(null)

export function useFiling(): FilingState {
  const value = use(FilingContext)
  if (!value) throw new Error('FilingContext の外で使っています')
  return value
}

export const STATUS_NAMES: Record<ClosingState, [tone: string, name: string]> = {
  NOT_IMPORTED: ['', '取り込んでいない'],
  UP_TO_DATE: ['ok', '最新'],
  UP_TO_DATE_SAME_CONTENT: ['ok', '最新（締め直したが内容は同じ）'],
  NEWER_AVAILABLE: ['wa', '新しい決算がある'],
  WITHDRAWN: ['wa', '決算がやり直し中'],
  NOT_FOUND: ['bad', '決算サービスに無い決算'],
  TRIAL_CURRENT: ['ac', '今の帳簿と同じ試算'],
  TRIAL_OUTDATED: ['wa', '帳簿が変わりました'],
  FINAL_AVAILABLE: ['wa', '確定した決算がある'],
  UNKNOWN: ['', '確認できない'],
}

export const isLatest = (status: ClosingState | undefined): boolean =>
  status === 'UP_TO_DATE' || status === 'UP_TO_DATE_SAME_CONTENT'

export const LOSS_KINDS: Record<FilingSchemas['RegisteredLoss']['kind'], string> = {
  NET_LOSS: '純損失（青色）',
  VARIABLE_INCOME: '変動所得の損失',
  DISASTER_ASSET: '被災した事業用資産の損失',
  CASUALTY_LOSS: '雑損失',
  LISTED_STOCK: '上場株式等の譲渡損失',
  FUTURES: '先物取引の損失',
}
