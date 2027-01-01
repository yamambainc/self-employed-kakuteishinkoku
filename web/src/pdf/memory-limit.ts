/**
 * worker の中で、大きい領域の合計に上限を付ける。
 *
 * 小さいファイルでも、展開すると数 GB になる PDF が作れる。worker がメモリを使い切ると、ブラウザは、
 * 入力の途中の画面ごと止めてしまう。pdf.js には展開の大きさの上限が無いので、領域の確保を数える。
 * pdf.js より先に読み込む。
 */
const LIMIT = 256 * 1024 * 1024
/** これより小さい領域は数えない。 */
const LARGE = 1024 * 1024

let total = 0

/** 上限を超えたか。超えた後の結果は、途中までの文字かもしれないので使わない。 */
export const isOverLimit = () => total > LIMIT

globalThis.Uint8Array = new Proxy(Uint8Array, {
  construct(target, args: unknown[], self) {
    const [size] = args
    if (typeof size === 'number' && size >= LARGE) {
      total += size
      if (isOverLimit()) throw new RangeError('too large')
    }
    return Reflect.construct(target, args, self) as Uint8Array
  },
})

// ブラウザの展開の機能は、上の数に入らない。無ければ、pdf.js は自分で展開する
Reflect.deleteProperty(globalThis, 'DecompressionStream')
