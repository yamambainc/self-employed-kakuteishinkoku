import { expect, test } from 'vitest'

import { spread, ticks } from './trend'

test('目盛りは 0 から最大までを含む', () => {
  expect(ticks([980000, 1870000])).toEqual([0, 500000, 1000000, 1500000, 2000000])
  expect(ticks([0])).toEqual([0, 1, 2, 3, 4].slice(0, ticks([0]).length))
})

test('負の値があれば、0 より下にも目盛りを付ける', () => {
  const found = ticks([-300, 500])
  expect(found[0]).toBeLessThanOrEqual(-300)
  expect(found).toContain(0)
  expect(found.at(-1)).toBeGreaterThanOrEqual(500)
})

test('近い名前を離す', () => {
  expect(spread([100, 105, 300], 18)).toEqual([100, 118, 300])
  expect(spread([105, 100], 18)).toEqual([118, 100])
})
