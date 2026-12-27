import { expect, test } from 'vitest'

import { addDays, dateTime, dayInYear, monthEnd, parseYen, yen } from './format'

test('負の金額は △ を付ける', () => {
  expect(yen(1234567)).toBe('1,234,567')
  expect(yen(-5500)).toBe('△ 5,500')
  expect(yen(0)).toBe('0')
})

test.each([
  ['5,500', 5500],
  ['５５００円', 5500],
  ['', null],
  ['-1', null],
  ['1.5', null],
  ['abc', null],
])('金額の入力 %s', (text, value) => {
  expect(parseYen(text)).toBe(value)
})

test('日時は日本時間で表示する', () => {
  expect(dateTime('2026-04-09T15:30:00.000000Z')).toBe('2026-04-10 00:30')
})

test('月と年をまたぐ日付', () => {
  expect(addDays('2026-01-03', -7)).toBe('2025-12-27')
  expect(addDays('2026-04-30', 1)).toBe('2026-05-01')
})

test('帳票の日付は、その年の中にする', () => {
  // 日本時間では 2027 年になっている
  const now = new Date('2026-12-31T15:30:00Z')
  expect(dayInYear(2026, now)).toBe('2026-12-31')
  expect(dayInYear(2027, now)).toBe('2027-01-01')
})

test('月の終わりの日', () => {
  expect(monthEnd('2026-02')).toBe('2026-02-28')
  expect(monthEnd('2028-02')).toBe('2028-02-29')
  expect(monthEnd('2026-12')).toBe('2026-12-31')
})
