import { expect, test } from 'vitest'

import type { Schemas } from '../api/client'
import {
  apportion,
  fitsSide,
  isComplete,
  newLine,
  splitLine,
  toAssetDraft,
  toContent,
  totals,
  withPartner,
  type Draft,
} from './entry'

const draft: Draft = {
  date: '2026-04-10',
  description: '通信費',
  documents: [{ id: 'd1', file_name: 'receipt.pdf' }],
  lines: [
    newLine('DEBIT', { account: 'communication', amount: '3,000' }),
    newLine('CREDIT', { account: 'ordinary_deposit', amount: '5,500', fixed: true }),
  ],
}

test('差額が 0 になるまで登録できない', () => {
  expect(totals(draft.lines).difference).toBe(-2500)
  expect(isComplete(draft)).toBe(false)
})

test('行を分けると、残りの額が入る', () => {
  const split = splitLine(draft, 'DEBIT')
  expect(split.lines.map((l) => [l.side, l.amount])).toEqual([
    ['DEBIT', '3,000'],
    ['DEBIT', '2,500'],
    ['CREDIT', '5,500'],
  ])
  const second = split.lines[1]
  if (!second) throw new Error('行がない')
  second.account = 'owner_draw'
  expect(isComplete(split)).toBe(true)
})

test('空の項目は null で送る', () => {
  const content = toContent(draft)
  expect(content.document_ids).toEqual(['d1'])
  expect(content.lines[0]).toMatchObject({
    amount: 3000,
    partner_id: null,
    tax_category_code: null,
    invoice_status: null,
    tax_amount: null,
  })
})

test('家事の分を、事業主貸の行に分ける', () => {
  const line = newLine('DEBIT', { account: 'communication', amount: '5,500' })
  const before = { ...draft, lines: [line, newLine('CREDIT', { amount: '5,500' })] }
  const split = (business_amount: number, private_amount: number) => ({
    business_amount,
    private_amount,
    private_account_code: 'owner_draw',
  })
  const after = apportion(before, line.key, split(4400, 1100))
  expect(after.lines.map((l) => [l.account, l.amount])).toEqual([
    ['communication', '4,400'],
    ['owner_draw', '1,100'],
    ['', '5,500'],
  ])
  // 100% なら分けない
  expect(apportion(before, line.key, split(5500, 0))).toBe(before)
  // 計算の間に額を変えた行と、消した行は、そのままにする
  expect(apportion(before, line.key, split(800, 200))).toBe(before)
  expect(apportion(draft, line.key, split(4400, 1100))).toBe(draft)
})

test('固定資産の科目に変えた行を、同じ順の行に入れる', () => {
  const made = toAssetDraft(draft, [
    { account_code: 'tools', tax_category_code: 'purchase_out_of_scope' },
    { account_code: 'ordinary_deposit', tax_category_code: null },
  ])
  expect(made.lines.map((l) => [l.account, l.tax, l.amount])).toEqual([
    ['tools', 'purchase_out_of_scope', '3,000'],
    ['ordinary_deposit', '', '5,500'],
  ])
})

const account = (code: string, category: Schemas['Account']['category'], is_active = true) =>
  ({ code, category, is_active }) as Schemas['Account']
const ACCOUNTS = [
  account('books', 'EXPENSE'),
  account('sales', 'REVENUE'),
  account('cash', 'ASSET'),
  account('old', 'EXPENSE', false),
]
const partner = (default_account_code: string | null, is_active = true) =>
  ({ id: 'p1', default_account_code, is_active }) as Schemas['Partner']

test('取引先を選ぶと、空の科目に既定の科目が入り、前の税区分は残らない', () => {
  const line = newLine('DEBIT', { tax: 'purchase_exempt', invoice: 'NONE' })
  expect(withPartner(line, 'p1', partner('books'), ACCOUNTS)).toEqual({
    partner: 'p1',
    account: 'books',
    tax: '',
    invoice: '',
    taxAmount: '',
    category: '',
    settles: '',
  })
})

test('科目が入っている行と、使えない既定の科目では、取引先だけを変える', () => {
  const only = { partner: 'p1' }
  const debit = newLine('DEBIT')
  const credit = newLine('CREDIT')
  const filled = newLine('DEBIT', { account: 'cash', tax: 'x' })
  expect(withPartner(filled, 'p1', partner('books'), ACCOUNTS)).toEqual(only)
  expect(withPartner(debit, 'p1', partner(null), ACCOUNTS)).toEqual(only)
  expect(withPartner(debit, 'p1', partner('old'), ACCOUNTS)).toEqual(only)
  expect(withPartner(debit, 'p1', partner('books', false), ACCOUNTS)).toEqual(only)
  // 借方の収益と、貸方の経費
  expect(withPartner(debit, 'p1', partner('sales'), ACCOUNTS)).toEqual(only)
  expect(withPartner(credit, 'p1', partner('books'), ACCOUNTS)).toEqual(only)
  expect(withPartner(credit, 'p1', partner('sales'), ACCOUNTS)).toMatchObject({ account: 'sales' })
  expect(withPartner(debit, '', undefined, ACCOUNTS)).toEqual({ partner: '' })
  expect(ACCOUNTS.map((a) => fitsSide(a, 'DEBIT'))).toEqual([true, false, true, true])
})
