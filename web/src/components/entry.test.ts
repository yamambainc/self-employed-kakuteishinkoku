import { expect, test } from 'vitest'

import { apportion, isComplete, newLine, splitLine, toContent, totals, type Draft } from './entry'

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
  const after = apportion(before, line.key, 4400, 'owner_draw')
  expect(after.lines.map((l) => [l.account, l.amount])).toEqual([
    ['communication', '4,400'],
    ['owner_draw', '1,100'],
    ['', '5,500'],
  ])
  // 100% なら分けない
  expect(apportion(before, line.key, 5500, 'owner_draw')).toBe(before)
})
