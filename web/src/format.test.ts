import { expect, test } from 'vitest'

import {
  addDays,
  dateTime,
  dayInYear,
  monthEnd,
  nextMonth,
  parseRatio,
  parseYen,
  percent,
  reportDay,
  yen,
} from './format'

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

test('帳票の初めの日付は、締めた年分では年末にする', () => {
  const now = new Date('2026-12-28T03:00:00Z')
  expect(reportDay({ year: 2026, state: 'OPEN' }, now)).toBe('2026-12-28')
  expect(reportDay({ year: 2026, state: 'CLOSED' }, now)).toBe('2026-12-31')
})

test.each([
  ['2026-04-10', '2026-05-10'],
  ['2026-12-25', '2027-01-25'],
  ['2026-01-30', '2026-02-28'],
  // 月の終わりは、次の月の終わりにする
  ['2026-04-30', '2026-05-31'],
])('次の月の同じ日 %s', (day, expected) => {
  expect(nextMonth(day)).toBe(expected)
})

test('月の終わりの日', () => {
  expect(monthEnd('2026-02')).toBe('2026-02-28')
  expect(monthEnd('2028-02')).toBe('2028-02-29')
  expect(monthEnd('2026-12')).toBe('2026-12-31')
})

test.each([
  ['80', 80, 100],
  ['80%', 80, 100],
  ['３７.５', 375, 1000],
  ['5/12', 5, 12],
  ['0', 0, 100],
])('割合の入力 %s', (text, num, den) => {
  expect(parseRatio(text)).toEqual({ business_num: num, business_den: den })
})

test.each(['', '101', '-1', '5/0', '7/5', 'abc'])('割合にできない入力 %s', (text) => {
  expect(parseRatio(text)).toBeNull()
})

test('割合の表示', () => {
  expect(percent({ business_num: 375, business_den: 1000 })).toBe('37.5%')
  expect(percent({ business_num: 5, business_den: 12 })).toBe('5/12')
})
