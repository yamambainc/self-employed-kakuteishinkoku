/** 0 と最大、最小を含む、区切りのよい目盛り。 */
export function ticks(values: number[], count = 4): number[] {
  const max = Math.max(0, ...values)
  const min = Math.min(0, ...values)
  const rough = Math.max(max - min, 4) / count
  const unit = 10 ** Math.floor(Math.log10(rough))
  const step = [1, 2, 2.5, 5, 10].map((n) => n * unit).find((n) => n >= rough) ?? 10 * unit
  const size = Math.max(1, Math.round(step))
  const found: number[] = []
  // 金額がすべて 0 でも、上と下の 2 本を引く
  for (let v = Math.floor(min / size) * size; found.length < 2 || v < max + size; v += size) {
    found.push(v)
  }
  return found
}

/** 終わりの名前が重ならないように、上から順にずらす。 */
export function spread(positions: number[], gap: number): number[] {
  const order = positions.map((y, i) => ({ y, i })).sort((a, b) => a.y - b.y)
  let last = -Infinity
  const result = [...positions]
  for (const { y, i } of order) {
    last = Math.max(y, last + gap)
    result[i] = last
  }
  return result
}
