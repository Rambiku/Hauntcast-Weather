import type { ReactNode } from 'react'
import styles from './HazardArt.module.css'

/**
 * Short looping illustrations, one per hazard. Each has a plain-language
 * description in i18n (`scene.<slug>`) that HazardScene exposes to screen readers.
 * Animated groups sit inside the positioned ones: a CSS animation replaces the
 * SVG transform attribute of the element it runs on.
 */

const House = ({ x, y = 80, s = 1 }: { x: number; y?: number; s?: number }) => (
  <g transform={`translate(${x} ${y}) scale(${s})`}>
    <path d="M-12 0 V-14 H12 V0 Z" fill="#d9c7a7" />
    <path d="M-15 -13 L0 -25 L15 -13 Z" fill="#a4442c" />
    <rect x="-3.5" y="-9" width="7" height="9" fill="#5b3b25" />
    <rect x="-10" y="-11" width="5" height="4" fill="#8fc6e8" />
    <rect x="5" y="-11" width="5" height="4" fill="#8fc6e8" />
  </g>
)

/** A simple person: head, body, arms and legs. */
const Person = ({ x, y, cls, color = '#3b82f6' }: { x: number; y: number; cls?: string; color?: string }) => (
  <g transform={`translate(${x} ${y})`}>
    <g className={cls}>
      <circle cx="0" cy="-22" r="5" fill="#e0b48a" />
      <path d="M-4.5 -16 H4.5 L5 2 H-5 Z" fill={color} />
      <g stroke="#e0b48a" strokeWidth="2.2" strokeLinecap="round">
        <path d="M-5 -13 L-9 -3 M5 -13 L9 -3" />
      </g>
      <g stroke="#334155" strokeWidth="2.6" strokeLinecap="round">
        <path d="M-2.5 2 L-4 14 M2.5 2 L4 14" />
      </g>
    </g>
  </g>
)

const Cloud = ({ x, y, s = 1, dark }: { x: number; y: number; s?: number; dark?: boolean }) => (
  <g transform={`translate(${x} ${y}) scale(${s})`}>
    <path
      d="M-26 6 Q-30 -6 -18 -8 Q-14 -20 0 -16 Q12 -24 20 -10 Q32 -8 28 6 Z"
      fill={dark ? '#4b5563' : '#cbd5e1'}
      stroke={dark ? '#374151' : '#94a3b8'}
      strokeWidth="1.2"
    />
  </g>
)

const Rain = ({ from, to, top = 30 }: { from: number; to: number; top?: number }) => (
  <g className={styles.rain} stroke="#93c5fd" strokeWidth="1.4" strokeLinecap="round">
    {Array.from({ length: Math.floor((to - from) / 7) }, (_, i) => {
      const x = from + i * 7
      return <path key={i} d={`M${x} ${top + (i % 3) * 6} l-2 7`} style={{ animationDelay: `${(i % 5) * 0.12}s` }} />
    })}
  </g>
)

const Ground = ({ color = '#4d7c3a' }: { color?: string }) => <path d="M0 80 H120 V100 H0 Z" fill={color} />

const Sun = ({ x, y, r = 13, uv }: { x: number; y: number; r?: number; uv?: boolean }) => (
  <g transform={`translate(${x} ${y})`}>
    <g className={styles.spin}>
      {Array.from({ length: 12 }, (_, i) => (
        <path key={i} d={`M0 ${-r - 3} L-2.5 ${-r - 10} L2.5 ${-r - 10} Z`} fill={uv ? '#a855f7' : '#fbbf24'} transform={`rotate(${i * 30})`} />
      ))}
    </g>
    <circle r={r} fill="#f59e0b" className={styles.burn} />
  </g>
)

const Umbrella = ({ color }: { color: string }) => (
  <g>
    <path d="M-14 -32 Q0 -46 14 -32 Z" fill={color} />
    <path d="M0 -39 V-12" stroke="#1f2937" strokeWidth="1.4" />
  </g>
)

const Tree = ({ x, y = 80 }: { x: number; y?: number }) => (
  <g transform={`translate(${x} ${y})`}>
    <path d="M0 0 V-12" stroke="#6b4423" strokeWidth="3" />
    <path d="M0 -40 L-12 -12 H12 Z" fill="#2f6b2a" />
  </g>
)

const SCENES: Record<string, () => ReactNode> = {
  sismo: () => (
    <>
      <g className={styles.quake}>
        <Ground color="#6b4f3a" />
        <House x={34} />
        <House x={92} s={0.85} />
        <Person x={64} y={66} cls={styles.wobble} />
      </g>
      <path className={styles.crack} d="M58 80 L62 86 L56 90 L63 95 L59 100" stroke="#1f1a17" strokeWidth="2" fill="none" />
      <path d="M8 40 l8 -5 M104 38 l8 4 M14 52 l-6 2 M108 52 l6 2" stroke="#f87171" strokeWidth="1.6" className={styles.shockLines} />
    </>
  ),
  lluvia_intensa: () => (
    <>
      <Ground />
      <Cloud x={46} y={28} s={1.1} dark />
      <Cloud x={90} y={24} s={0.8} dark />
      <Rain from={22} to={108} />
      <House x={96} />
      <g transform="translate(40 66)">
        <Person x={0} y={0} />
        <Umbrella color="#2563eb" />
      </g>
    </>
  ),
  huayco: () => (
    <>
      {/* A ravine: mud and rocks rush down its bed. */}
      <path d="M0 18 L44 30 L56 100 H0 Z" fill="#7c6a58" />
      <path d="M120 14 L78 28 L66 100 H120 Z" fill="#7c6a58" />
      <path d="M44 30 Q52 60 56 100 H66 Q70 60 78 28 Z" fill="#5a3a1e" />
      <path className={styles.mudflow} d="M50 30 Q58 62 60 100 M60 28 Q64 64 62 100 M70 30 Q66 62 64 100" stroke="#a0703f" strokeWidth="4" fill="none" strokeLinecap="round" />
      <g fill="#3b2a1a">
        <circle className={styles.rock} cx="56" cy="40" r="4" />
        <circle className={styles.rock} cx="64" cy="46" r="3" style={{ animationDelay: '0.8s' }} />
        <circle className={styles.rock} cx="60" cy="38" r="3.5" style={{ animationDelay: '1.6s' }} />
      </g>
      <House x={20} y={92} s={0.8} />
      <Person x={98} y={72} cls={styles.flee} color="#f97316" />
      <path d="M84 48 l-6 -3 M86 54 l-7 0 M84 60 l-6 3" stroke="#fde68a" strokeWidth="1.6" strokeLinecap="round" className={styles.shockLines} />
    </>
  ),
  inundacion: () => (
    <>
      <Ground />
      <House x={28} y={80} />
      <House x={60} y={80} s={1.1} />
      <House x={94} y={80} s={0.9} />
      <g className={styles.waterRise}>
        <path d="M-20 70 Q0 64 20 70 T60 70 T100 70 T140 70 V100 H-20 Z" fill="#1d4ed8" opacity="0.85" />
        <path d="M-20 70 Q0 64 20 70 T60 70 T100 70 T140 70" stroke="#93c5fd" strokeWidth="1.6" fill="none" className={styles.wave} />
      </g>
    </>
  ),
  tormenta_electrica: () => (
    <>
      <Ground />
      <Cloud x={60} y={24} s={1.4} dark />
      <path className={styles.bolt} d="M64 34 L54 54 H63 L52 76 L74 48 H64 L72 34 Z" fill="#fde047" stroke="#fef9c3" strokeWidth="1" />
      <Rain from={18} to={44} top={36} />
      <Rain from={82} to={112} top={36} />
      <House x={96} />
    </>
  ),
  helada: () => (
    <>
      <Ground color="#e2eef8" />
      <path d="M0 80 H120" stroke="#93c5fd" strokeWidth="2" />
      <g fill="#e0f2fe" className={styles.snow}>
        {[14, 34, 52, 78, 96, 108].map((x, i) => (
          <text key={x} x={x} y={14 + (i % 3) * 10} fontSize="9" style={{ animationDelay: `${i * 0.4}s` }}>❄</text>
        ))}
      </g>
      <Person x={62} y={68} cls={styles.shiver} color="#0ea5e9" />
      <House x={24} />
    </>
  ),
  ola_calor: () => (
    <>
      <Ground color="#b45309" />
      <Sun x={86} y={28} />
      <g className={styles.heatWaves} stroke="#fdba74" strokeWidth="1.6" fill="none" opacity="0.85">
        <path d="M10 70 q5 -5 10 0 t10 0 t10 0" />
        <path d="M54 64 q5 -5 10 0 t10 0 t10 0" />
      </g>
      <g transform="translate(30 70)">
        <rect x="-3" y="-30" width="6" height="26" rx="3" fill="#f8fafc" stroke="#94a3b8" />
        <rect x="-1.5" y="-24" width="3" height="20" fill="#ef4444" className={styles.mercury} />
        <circle cx="0" cy="-3" r="5" fill="#ef4444" />
      </g>
      <Person x={62} y={68} cls={styles.wilt} color="#f97316" />
    </>
  ),
  radiacion_uv: () => (
    <>
      <Ground color="#c2a46b" />
      <Sun x={60} y={26} r={12} uv />
      <g className={styles.uvRays} stroke="#a855f7" strokeWidth="1.6" strokeDasharray="3 4">
        <path d="M48 42 L30 74 M60 44 V74 M72 42 L90 74" />
      </g>
      <g transform="translate(88 68)">
        <Person x={0} y={0} color="#16a34a" />
        <Umbrella color="#f43f5e" />
      </g>
    </>
  ),
  viento_fuerte: () => (
    <>
      <Ground />
      <g stroke="#e2e8f0" strokeWidth="1.6" fill="none" strokeLinecap="round" className={styles.gust}>
        <path d="M4 30 H54 q8 0 8 -6 t-6 -6" />
        <path d="M10 48 H76 q8 0 8 6 t-6 6" />
        <path d="M2 64 H40" />
      </g>
      <g transform="translate(90 80)">
        <g className={styles.bend}>
          <path d="M0 0 V-14" stroke="#6b4423" strokeWidth="3" />
          <path d="M0 -42 L-12 -14 H12 Z" fill="#2f6b2a" />
        </g>
      </g>
      <House x={30} />
    </>
  ),
  incendio_forestal: () => (
    <>
      <Ground color="#3f2a14" />
      {[22, 58, 94].map((x, i) => (
        <g key={x}>
          <Tree x={x} />
          <g transform={`translate(${x} 80)`}>
            <path className={styles.flame} style={{ animationDelay: `${i * 0.2}s` }} d="M0 -46 Q-12 -28 -6 -14 Q0 -22 0 -14 Q6 -24 8 -14 Q12 -30 0 -46 Z" fill="#f97316" />
          </g>
        </g>
      ))}
      <g className={styles.smoke} fill="#9ca3af" opacity="0.6">
        <circle cx="30" cy="24" r="6" />
        <circle cx="64" cy="18" r="8" />
        <circle cx="98" cy="22" r="6" />
      </g>
    </>
  ),
  niebla: () => (
    <>
      <Ground />
      <House x={30} />
      <House x={88} />
      <g transform="translate(58 76)">
        <rect x="-10" y="-6" width="20" height="7" rx="2" fill="#475569" />
        <circle className={styles.lights} cx="-11" cy="-3" r="2" fill="#fde047" />
      </g>
      <g className={styles.fogDrift} fill="#e5e7eb" opacity="0.8">
        <ellipse cx="30" cy="62" rx="34" ry="8" />
        <ellipse cx="86" cy="50" rx="36" ry="9" />
        <ellipse cx="54" cy="72" rx="40" ry="6" />
      </g>
    </>
  ),
}

SCENES.nevada = SCENES.helada
SCENES.friaje = SCENES.helada
SCENES.sequia = SCENES.ola_calor
SCENES.tornado = SCENES.viento_fuerte
SCENES.ciclon_tropical = SCENES.viento_fuerte
SCENES.volcan = SCENES.incendio_forestal
SCENES.calidad_aire = SCENES.niebla

export function HazardArt({ hazard }: { hazard: string }) {
  const scene = SCENES[hazard]
  if (!scene) return null
  return (
    <svg className={styles.art} viewBox="0 0 120 100" aria-hidden="true" focusable="false" data-testid="hazard-animation" data-hazard={hazard}>
      <defs>
        <linearGradient id={`sky-${hazard}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#120f1c" />
          <stop offset="1" stopColor="#3a3148" />
        </linearGradient>
      </defs>
      <rect width="120" height="100" fill={`url(#sky-${hazard})`} />
      <g fill="#fff7e6" opacity="0.6">
        <circle cx="10" cy="10" r="0.7" />
        <circle cx="30" cy="6" r="0.5" />
        <circle cx="104" cy="12" r="0.6" />
        <circle cx="80" cy="5" r="0.5" />
      </g>
      {scene()}
    </svg>
  )
}
