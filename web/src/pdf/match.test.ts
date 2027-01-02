import { expect, test } from 'vitest'

import { matchEntries } from './match'
import type { Found } from './receipt'

const found = (days: string[], amounts: number[]): Found => ({
  days: { values: days, isSure: false },
  amounts: { values: amounts, isSure: false },
})
const entry = (id: string, entry_date: string, amount: number, documents: unknown[] = []) => ({
  id,
  year: Number(entry_date.slice(0, 4)),
  entry_date,
  amount,
  documents,
})
const match = (
  days: string[],
  amounts: number[],
  entries: ReturnType<typeof entry>[],
  closed: number[] = [],
) => {
  const result = matchEntries(found(days, amounts), entries, new Set(closed))
  return result && [result.amount, result.entry?.id ?? null]
}
const DAY = ['2026-07-10']

test('金額の候補のうち、仕訳と一致する 1 つを選ぶ', () => {
  expect(match(DAY, [3300, 2800], [entry('a', '2026-07-12', 2800)])).toEqual([2800, 'a'])
  expect(match(DAY, [3300], [entry('a', '2026-07-12', 2800)])).toBeNull()
})

test('同じ額の仕訳が 2 件あれば、金額だけを選ぶ', () => {
  const entries = [entry('a', '2026-07-12', 2800), entry('b', '2026-07-13', 2800)]
  expect(match(DAY, [3300, 2800], entries)).toEqual([2800, null])
  // 金額ごとに読むので、同じ仕訳が重なることがある
  expect(
    match(DAY, [2800], [entry('a', '2026-07-12', 2800), entry('a', '2026-07-12', 2800)]),
  ).toEqual([2800, 'a'])
})

test('2 つの金額がそれぞれ一致すれば、どちらも選ばない', () => {
  const entries = [entry('a', '2026-07-12', 2800), entry('b', '2026-07-13', 3300)]
  expect(match(DAY, [3300, 2800], entries)).toBeNull()
})

test.each([
  ['2026-07-02', false],
  ['2026-07-03', true],
  ['2026-07-24', true],
  ['2026-07-25', false],
])('書類の日付が 7 月 10 日なら、%s の仕訳と照らすか: %s', (day, isMatched) => {
  expect(match(DAY, [2800], [entry('a', day, 2800)]) !== null).toBe(isMatched)
})

test('取引日の候補が無いときと、証憑のある仕訳、締めた年分の仕訳とは照らさない', () => {
  expect(match([], [2800], [entry('a', '2026-07-12', 2800)])).toBeNull()
  expect(match(DAY, [2800], [entry('a', '2026-07-12', 2800, [{}])])).toBeNull()
  expect(match(DAY, [2800], [entry('a', '2026-07-12', 2800)], [2026])).toBeNull()
})

test('同じ額の仕訳を全部は読めなければ、仕訳を選ばない', () => {
  const entries = [entry('a', '2026-07-12', 2800)]
  const run = (partial: number[]) =>
    matchEntries(found(DAY, [3300, 2800]), entries, new Set(), new Set(partial))
  expect(run([2800])).toEqual({ amount: 2800, entry: null })
  // ほかの金額も、一致するかもしれない
  expect(run([3300])).toBeNull()
})
