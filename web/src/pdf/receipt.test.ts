import { expect, test } from 'vitest'

import { NOTHING, readReceipt, type Item } from './receipt'

/** 行ごとに、[左の位置, 文字] を並べたもの。1 文字を 10 の幅とする。 */
const page = (...rows: [number, string][][]): Item[] =>
  rows.flatMap((row, no) =>
    row.map(([x, text]) => ({ text, x, y: no * 20, width: text.length * 10, size: 10 })),
  )
type Row = [number, string][]
const found = (...rows: Row[]) => readReceipt([page(...rows)])
/** 欄に入る値と、利用者が選ぶ候補。 */
const show = <T>({ values, isSure }: { values: T[]; isSure: boolean }) =>
  isSure ? values[0] : values
const day = (...rows: Row[]) => show(found(...rows).days)
const amount = (...rows: Row[]) => show(found(...rows).amounts)
/** 見出しと額を、左右に離して置いた行。 */
const line = (label: string, value: string): Row => [
  [0, label],
  [400, value],
]

test('見出しの付いた日付と合計を読む', () => {
  const rows: Row[] = [
    [[0, '領収書']],
    [[300, '発行日：2026年4月10日']],
    [[300, 'お支払期限 2026/05/31']],
    line('小計', '¥3,000'),
    line('消費税（10%）', '¥300'),
    line('合計（税込）', '¥3,300'),
  ]
  expect([day(...rows), amount(...rows)]).toEqual(['2026-04-10', 3300])
})

test('見出しの下にある値を読む', () => {
  const header: Row = [
    [0, '小計'],
    [100, '消費税'],
    [200, '合計'],
  ]
  const values: Row = [
    [0, '3,000'],
    [100, '300'],
    [195, '3,300'],
  ]
  expect(amount(header, values)).toBe(3300)
})

test.each([
  ['2026/4/1', '2026-04-01'],
  ['2026-04-01', '2026-04-01'],
  ['2026.04.01', '2026-04-01'],
  ['２０２６年　４月　１日', '2026-04-01'],
  ['令和8年4月1日', '2026-04-01'],
  ['令和元年5月1日', '2019-05-01'],
  ['R8.4.1', '2026-04-01'],
  ['2026/4/1 12:34', '2026-04-01'],
  ['2026年4月1日 発行', '2026-04-01'],
  ['領収書 2026年4月1日', '2026-04-01'],
  ['Date paid April 1, 2026', '2026-04-01'],
  ['Apr 1, 2026', '2026-04-01'],
])('日付 %s を読む', (text, value) => {
  expect(day([[0, text]])).toBe(value)
})

test.each([
  '2026年2月30日',
  '2026/13/1',
  '12026/4/1',
  '2026/4/1〜2026/4/30',
  '有効期限 2026/4/1',
  '2026年7月31日までにお支払いください',
  'ご利用期間: 2026年7月1日～2026年7月31日',
  '2026年7月1日 から 2026年7月31日',
  '設立 2020/04/01',
  '2020年4月1日設立',
  '施行日 2020/04/01',
  '納品日 2026/04/01',
  '検収日 2026/04/01',
  'Next billing date August 5, 2026',
  '次のお支払日 2026年8月1日',
])('取引日でないもの %s を読まない', (text) => {
  expect(day([[0, text]])).toEqual([])
})

test('セルや行が分かれた期間を読まない', () => {
  const [from, to] = ['2026年7月1日', '2026年7月31日']
  expect(
    day([
      [0, 'ご利用期間:'],
      [200, from],
      [400, '～'],
      [500, to],
    ]),
  ).toEqual([])
  expect(
    day([
      [0, from],
      [200, `～${to}`],
    ]),
  ).toEqual([])
  expect(day([[0, `${from}～`]], [[0, to]])).toEqual([])
})

test('次回の日付があっても、今回の日付を読む', () => {
  expect(day([[0, 'Paid on July 5, 2026']], [[0, 'Next billing date August 5, 2026']])).toBe(
    '2026-07-05',
  )
  expect(day(line('領収書', '2026年7月1日'), line('次のお支払日', '2026年8月1日'))).toBe(
    '2026-07-01',
  )
})

test.each(['お支払日', 'お振込日', 'お引落日', '開店記念日'])(
  '取引日と言い切れない %s は、利用者が選ぶ',
  (label) => {
    expect(day([[0, '請求書']], line(label, '2026/08/31'))).toEqual(['2026-08-31'])
  },
)

test.each([
  ['￥３，３００－', 3300],
  ['\\3,300', 3300],
  ['3,300 円', 3300],
  ['合 計 3300', 3300],
  ['計 3,300', 3300],
  ['お会計 3,300', 3300],
  ['領収金額 3,300', 3300],
  ['Total ¥3,300', 3300],
  ['金額 ¥3,300(消費税込)', 3300],
  ['総額（消費税10%込）¥3,300', 3300],
  ['合計 ¥3,300（内消費税 ¥300）', 3300],
])('金額 %s を読む', (text, value) => {
  expect(amount([[0, text]])).toBe(value)
})

test.each([
  '小計 ¥3,000',
  '合計（税抜） ¥3,000',
  '10%対象 ¥3,000',
  'お預り ¥5,000',
  '値引 -¥300',
  '-¥300',
  '電話 03-1234-5678',
  '登録番号 T1234567890123',
  '注文番号 1234567',
  '会計番号 1234567',
  '合計 3 点',
  '¥1 1,000',
  'Total $20.00',
  '\0\0 ¥3,300',
])('領収の額でないもの %s を読まない', (text) => {
  expect(amount([[0, text]])).toEqual([])
})

test('合計と、請求額や支払額が違えば、利用者が選ぶ', () => {
  expect(
    amount(line('商品合計(税込)', '3,300'), line('送料', '500'), line('ご請求額', '3,800')),
  ).toEqual([3300, 3800])
  expect(
    amount(line('合計(税込)', '3,300'), line('ポイント利用', '-500'), line('お支払金額', '2,800')),
  ).toEqual([3300, 2800])
  expect(
    amount(
      line('合計(税込)', '110,000'),
      line('源泉徴収税額', '-10,210'),
      line('ご請求金額', '99,790'),
    ),
  ).toEqual([110000, 99790])
})

test('税率ごとの合計を、全体の合計と分ける', () => {
  expect(amount(line('合計', '2,180'), line('10%税込合計', '1,100'))).toBe(2180)
})

/** 左から 150 ずつ離して置いた行。 */
const columns = (...texts: string[]): Row => texts.flatMap((t, i): Row => (t ? [[i * 150, t]] : []))

test('明細の列の額を、合計とみなさない', () => {
  const rates = [
    columns('税率', '税抜金額', '消費税', '合計(税込)'),
    columns('10%', '1,000', '100', '1,100'),
    columns('8%', '1,000', '80', '1,080'),
  ]
  expect(amount(line('請求金額', '2,180'), ...rates)).toBe(2180)
  expect(amount(...rates)).toEqual([])
  const items = [
    columns('品目', '数量', '合計(税込)'),
    columns('ペン', '1', '1,100'),
    columns('インク', '2', '2,200'),
  ]
  expect(amount(line('ご請求金額', '3,300'), ...items)).toBe(3300)
  expect(amount(...items)).toEqual([])
  const prices = [
    columns('品目', '数量', '金額'),
    columns('ペン', '1', '1,000'),
    columns('インク', '2', '2,000'),
  ]
  expect(amount(...prices, columns('', '計', '3,300'))).toBe(3300)
  expect(amount(...prices)).toEqual([])
  // 品名が次の行に続いても、表の続きとみなす
  expect(amount(items[0] ?? [], items[1] ?? [], columns('（黒）'), items[2] ?? [])).toEqual([])
})

test('列の多い合計の行では、税込の列を読む', () => {
  const total = columns('合計', '1,000', '100', '1,100')
  expect(amount(columns('税率', '税抜', '消費税', '税込'), total)).toBe(1100)
  // 列の見出しが無ければ、利用者が選ぶ
  expect(amount(total)).toEqual([1000, 100, 1100])
})

test('見出しの無い額は、ほかの額があれば、利用者が選ぶ', () => {
  expect(amount([[0, '¥3,300']])).toBe(3300)
  expect(amount([[0, '領収書']], [[0, '¥3,300']])).toBe(3300)
  expect(amount(line('小計', '¥3,000'), [[0, '¥3,300']])).toEqual([3300])
  expect(amount(line('クーポン', '¥500'))).toEqual([500])
})

test('上の行の文字だけでは意味の分からない値は、利用者が選ぶ', () => {
  expect(day([[0, '宿泊日']], [[0, '2026/08/10']])).toEqual(['2026-08-10'])
  expect(day([[0, 'TEL 03-0000-0000']], [[0, '2026/07/03 18:05']])).toBe('2026-07-03')
  expect(amount([[0, '残金']], [[0, '¥600']])).toEqual([600])
})

test('外貨の書類の額を読まない', () => {
  expect(amount(line('Total', '$22.00'), line('Tax', '(¥300)'))).toEqual([])
  expect(amount(line('Total', '$22.00'), [[0, '(¥300)']])).toEqual([])
})

test('1 字ずつ離した見出しを読む', () => {
  expect(
    amount(
      [
        [0, '合'],
        [40, '計'],
        [200, '¥3,300'],
      ],
      [[0, '¥3,000']],
    ),
  ).toBe(3300)
})

test('決められない日付は、3 つまで候補にする', () => {
  const rows = [8, 9, 10, 11].map((n): Row => [[0, `発行日 2026/04/${n}`]])
  expect(day(...rows.slice(0, 2))).toEqual(['2026-04-08', '2026-04-09'])
  expect(day(...rows)).toEqual([])
})

test('文字が無ければ、何も読まない', () => {
  expect(readReceipt([])).toEqual(NOTHING)
  expect(readReceipt([[]])).toEqual(NOTHING)
})
