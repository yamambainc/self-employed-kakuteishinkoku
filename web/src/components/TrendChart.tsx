import { useRef, useState } from 'react'

import { yen } from '../format'
import { spread, ticks } from './trend'

export interface Series {
  name: string
  color: string
  values: number[]
}

export const COLORS = { asset: 'var(--s1)', net: 'var(--s2)', liability: 'var(--s3)' }

const WIDTH = 1030
const LEFT = 90
const RIGHT = 120
const TOP = 12
const BOTTOM = 28

/** 月末ごとの折れ線。同じ数字の表を、呼び出す側で必ず添える。 */
export function TrendChart({
  months,
  series,
  height = 260,
}: {
  months: string[]
  series: Series[]
  height?: number
}) {
  const [at, setAt] = useState<number | null>(null)
  const svg = useRef<SVGSVGElement>(null)
  const scale = ticks(series.flatMap((s) => s.values))
  const low = scale[0] ?? 0
  const high = scale.at(-1) ?? 1
  const last = months.length - 1
  const x = (i: number) => LEFT + (last === 0 ? 0 : (i * (WIDTH - LEFT - RIGHT)) / last)
  const y = (v: number) => TOP + ((high - v) / (high - low)) * (height - TOP - BOTTOM)
  const names = spread(
    series.map((s) => y(s.values[last] ?? 0)),
    18,
  )
  // 月の名前が重ならないように、間を空けて書く
  const every = Math.ceil(months.length / 12)
  const move = (e: React.PointerEvent) => {
    const box = svg.current?.getBoundingClientRect()
    if (!box) return
    const px = ((e.clientX - box.left) / box.width) * WIDTH
    const index = Math.round(((px - LEFT) / (WIDTH - LEFT - RIGHT)) * last)
    setAt(Math.min(last, Math.max(0, Number.isFinite(index) ? index : 0)))
  }
  return (
    <figure className="trend">
      {series.length > 1 && (
        <figcaption className="row sm">
          {series.map((s) => (
            <span key={s.name}>
              <svg width="20" height="10" aria-hidden>
                <path d="M0 5h20" stroke={s.color} strokeWidth="2.5" />
              </svg>{' '}
              {s.name}
            </span>
          ))}
        </figcaption>
      )}
      <div className="plot">
        <svg
          ref={svg}
          viewBox={`0 0 ${WIDTH} ${height}`}
          role="img"
          aria-label={`${series.map((s) => s.name).join('、')}の推移`}
          onPointerMove={move}
          onPointerLeave={() => setAt(null)}
        >
          {scale.map((v) => (
            <g key={v}>
              <path
                d={`M${LEFT} ${y(v)}H${WIDTH - RIGHT}`}
                stroke={v === 0 ? '#b9c2cc' : '#e6eaef'}
              />
              <text x={LEFT - 10} y={y(v) + 4} textAnchor="end" className="axis">
                {yen(v)}
              </text>
            </g>
          ))}
          {months.map(
            (m, i) =>
              (last - i) % every === 0 && (
                <text key={m} x={x(i)} y={height - 8} textAnchor="middle" className="axis">
                  {m}
                </text>
              ),
          )}
          {at !== null && (
            <path d={`M${x(at)} ${TOP}V${height - BOTTOM}`} stroke="#b9c2cc" strokeWidth="1" />
          )}
          {series.map((s, n) => (
            <g key={s.name}>
              <path
                d={`M${s.values.map((v, i) => `${x(i)} ${y(v)}`).join('L')}`}
                fill="none"
                stroke={s.color}
                strokeWidth="2"
                strokeLinejoin="round"
                strokeLinecap="round"
              />
              <circle
                cx={x(at ?? last)}
                cy={y(s.values[at ?? last] ?? 0)}
                r="4.5"
                fill={s.color}
                stroke="#fff"
                strokeWidth="2"
              />
              <text x={x(last) + 12} y={(names[n] ?? 0) + 4} className="series">
                {s.name}
              </text>
            </g>
          ))}
        </svg>
        {at !== null && (
          <div
            className="tip"
            style={{
              left: `${(x(at) / WIDTH) * 100}%`,
              transform: `translateX(${at > last / 2 ? 'calc(-100% - 12px)' : '12px'})`,
            }}
          >
            <b>{months[at]}</b>
            {series.map((s) => (
              <div key={s.name} className="row">
                <i style={{ background: s.color }} />
                <span className="grow">{s.name}</span>
                <span className="n">{yen(s.values[at] ?? 0)}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </figure>
  )
}
