import { useEffect, useRef, useState } from 'react'

export type Series = { key: string; label: string; color: string; values: (number | null)[] }

/** Courbe temporelle légère (SVG) avec réticule et info-bulle au survol. Un seul axe. */
export function MiniChart({ times, series, format, height = 160, gaps }: {
  times: string[]; series: Series[]; format: (v: number) => string; height?: number; gaps?: boolean[]
}) {
  const [hover, setHover] = useState<number | null>(null)
  // largeur réelle en pixels : le texte des axes garde sa taille quelle que soit la largeur
  const box = useRef<HTMLDivElement>(null)
  const [W, setW] = useState(600)
  useEffect(() => {
    const el = box.current
    if (!el) return
    const ro = new ResizeObserver(([e]) => setW(Math.max(240, Math.round(e.contentRect.width))))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  const H = height
  const pad = { l: 64, r: 8, t: 10, b: 24 }
  const all = series.flatMap((s) => s.values.filter((v): v is number => v !== null))
  const max = Math.max(1, ...all) * 1.1
  const n = times.length
  const x = (i: number) => pad.l + (n <= 1 ? 0 : (i / (n - 1)) * (W - pad.l - pad.r))
  const y = (v: number) => H - pad.b - (v / max) * (H - pad.t - pad.b)
  const path = (vals: (number | null)[]) => {
    let d = ''
    let open = false
    vals.forEach((v, i) => {
      if (v === null) { open = false; return }
      d += `${open ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`
      open = true
    })
    return d
  }
  const ticks = [0, 0.5, 1].map((f) => (max / 1.1) * f)
  const fmtTime = (t: string) => new Date(t).toLocaleString(undefined, { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
  if (!n) return <div className="flex h-40 items-center justify-center text-sm text-slate-400">—</div>
  return (
    <div className="relative" ref={box}>
      {series.length > 1 && <div className="mb-2 flex gap-4 text-xs text-slate-500">
        {series.map((s) => <span key={s.key} className="flex items-center gap-1.5"><span className="h-0.5 w-4 rounded" style={{ background: s.color }} />{s.label}</span>)}
      </div>}
      <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} className="block max-w-full" role="img"
        onMouseLeave={() => setHover(null)}
        onMouseMove={(e) => {
          const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect()
          const px = ((e.clientX - r.left) / r.width) * W
          setHover(Math.max(0, Math.min(n - 1, Math.round(((px - pad.l) / (W - pad.l - pad.r)) * (n - 1)))))
        }}>
        {ticks.map((v) => <g key={v}>
          <line x1={pad.l} x2={W - pad.r} y1={y(v)} y2={y(v)} strokeDasharray={v ? '3 4' : undefined} className="stroke-slate-200 dark:stroke-slate-800" />
          <text x={pad.l - 8} y={y(v) + 3} textAnchor="end" className="fill-slate-400 text-[11px]">{format(v)}</text>
        </g>)}
        {gaps?.map((g, i) => g && <rect key={i} x={x(i) - 2} y={pad.t} width={4} height={H - pad.t - pad.b} className="fill-rose-500/15" />)}
        {series.length === 1 && (() => {
          const vals = series[0].values
          const first = vals.findIndex((v) => v !== null)
          const last = vals.length - 1 - [...vals].reverse().findIndex((v) => v !== null)
          if (first < 0 || vals.some((v, i) => v === null && i > first && i < last)) return null
          const id = `mc-${series[0].key}`
          return <g>
            <defs><linearGradient id={id} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={series[0].color} stopOpacity={0.22} /><stop offset="1" stopColor={series[0].color} stopOpacity={0} /></linearGradient></defs>
            <path d={`${path(vals)}L${x(last).toFixed(1)},${y(0)}L${x(first).toFixed(1)},${y(0)}Z`} fill={`url(#${id})`} />
          </g>
        })()}
        {series.map((s) => <path key={s.key} d={path(s.values)} fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />)}
        <text x={pad.l} y={H - 4} className="fill-slate-400 text-[11px]">{fmtTime(times[0])}</text>
        <text x={W - pad.r} y={H - 4} textAnchor="end" className="fill-slate-400 text-[11px]">{fmtTime(times[n - 1])}</text>
        {hover !== null && <line x1={x(hover)} x2={x(hover)} y1={pad.t} y2={H - pad.b} className="stroke-slate-300 dark:stroke-slate-600" />}
        {hover !== null && series.map((s) => s.values[hover] !== null &&
          <circle key={s.key} cx={x(hover)} cy={y(s.values[hover] as number)} r={4} fill={s.color} className="stroke-white dark:stroke-slate-900" strokeWidth={2} />)}
      </svg>
      {hover !== null && <div className="pointer-events-none absolute top-6 z-10 -translate-x-1/2 rounded-lg bg-slate-900 px-3 py-2 text-xs text-white shadow-lg"
        style={{ left: `${(x(hover) / W) * 100}%` }}>
        <div className="mb-1 text-slate-300">{fmtTime(times[hover])}</div>
        {series.map((s) => <div key={s.key} className="flex items-center gap-2"><span className="h-2 w-2 rounded-full" style={{ background: s.color }} />{s.label} : {s.values[hover] === null ? '—' : format(s.values[hover] as number)}</div>)}
        {gaps?.[hover] && <div className="text-rose-300">⚠</div>}
      </div>}
    </div>
  )
}
