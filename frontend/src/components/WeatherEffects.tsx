import { useMemo, type CSSProperties } from 'react'
import type { Atmosphere, Mood } from '../lib/atmosphere'
import { ParticleCanvas, type ParticleKind } from './ParticleCanvas'
import styles from './WeatherEffects.module.css'

const PARTICLES: Record<Mood, ParticleKind | null> = {
  calm: 'wisps',
  rain: 'rain',
  storm: 'rain',
  quake: 'ash',
  heat: 'wisps',
  fire: 'embers',
  cold: 'snow',
  wind: 'debris',
  fog: 'wisps',
  ash: 'ash',
}

/** A glowing, see-through moon (or a hot sun in a heat wave or fire). No face. */
function Orb({ hot }: { hot: boolean }) {
  return (
    <svg className={`${styles.orb} ${hot ? styles.sun : ''}`} viewBox="0 0 120 120" aria-hidden="true">
      <defs>
        <radialGradient id="orbHalo" cx="50%" cy="50%" r="50%">
          <stop offset="45%" stopColor={hot ? '#ff9a3c' : '#f3ead0'} stopOpacity="0.45" />
          <stop offset="100%" stopColor={hot ? '#ff5a1a' : '#c9d3ff'} stopOpacity="0" />
        </radialGradient>
        <radialGradient id="orbBody" cx="40%" cy="38%" r="65%">
          <stop offset="0%" stopColor={hot ? '#ffd08a' : '#fbf6e6'} stopOpacity="0.95" />
          <stop offset="70%" stopColor={hot ? '#ff8a2a' : '#e2d8b8'} stopOpacity="0.85" />
          <stop offset="100%" stopColor={hot ? '#e0561a' : '#bfb394'} stopOpacity="0.7" />
        </radialGradient>
      </defs>
      <circle cx="60" cy="60" r="58" fill="url(#orbHalo)" />
      <circle cx="60" cy="60" r="32" fill="url(#orbBody)" />
      {!hot && (
        <g fill="#b8ad8d" opacity="0.55">
          <circle cx="48" cy="50" r="6" />
          <circle cx="70" cy="68" r="7.5" />
          <circle cx="68" cy="45" r="3.5" />
          <circle cx="52" cy="72" r="3" />
        </g>
      )}
    </svg>
  )
}

/** Dark clouds drifting across the top of the sky. No faces. */
function CloudBand() {
  return (
    <svg className={styles.clouds} viewBox="0 0 1200 260" preserveAspectRatio="xMidYMin slice" aria-hidden="true">
      <defs>
        <linearGradient id="cloudFill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#0d0b10" />
          <stop offset="1" stopColor="#2c2730" />
        </linearGradient>
      </defs>
      <g className={styles.cloudDrift}>
        <path
          d="M-100 0 H1300 V150 Q1240 195 1170 160 Q1110 215 1030 172 Q970 222 890 176 Q820 216 740 170 Q670 210 600 168 Q530 218 450 174 Q380 214 310 170 Q240 222 160 176 Q90 210 20 168 Q-40 196 -100 165 Z"
          fill="url(#cloudFill)"
          opacity="0.92"
        />
      </g>
    </svg>
  )
}

function Bats() {
  const bat =
    'M0 6 Q6 0 12 5 Q14 1 16 4 L18 2 L20 4 Q22 1 24 5 Q30 0 36 6 Q30 5 27 9 Q24 7 21 10 Q18 8 15 10 Q12 7 9 9 Q6 5 0 6 Z'
  return (
    <div className={styles.bats} aria-hidden="true">
      {[0, 1, 2].map((i) => (
        <svg key={i} className={styles.bat} style={{ '--i': i } as CSSProperties} viewBox="0 0 36 12">
          <path d={bat} fill="#0a0706" />
        </svg>
      ))}
    </div>
  )
}

/** A few dry leaves drifting down across the screen. */
function Leaves() {
  const leaf = 'M0 6 Q6 -2 14 2 Q10 10 0 6 Z M0 6 L14 2'
  return (
    <div className={styles.leaves} aria-hidden="true">
      {[0, 1, 2, 3, 4, 5].map((i) => (
        <svg key={i} className={styles.leaf} style={{ '--i': i } as CSSProperties} viewBox="-2 -4 18 14">
          <path d={leaf} fill={i % 2 ? '#7a4a22' : '#5c3a1c'} stroke="#3b2412" strokeWidth="0.6" />
        </svg>
      ))}
    </div>
  )
}

/** Deterministic pseudo-random numbers so the cracks do not change between renders. */
function seeded(seed: number) {
  let s = seed
  return () => {
    s = (s * 16807) % 2147483647
    return (s - 1) / 2147483646
  }
}

/** Jagged lines radiating from an impact point, like broken glass. */
function crackPaths(count: number, cx: number, cy: number, seed: number): string[] {
  const rand = seeded(seed)
  const paths: string[] = []
  for (let i = 0; i < count; i++) {
    const angle = (i / count) * Math.PI * 2 + rand() * 0.5
    let x = cx
    let y = cy
    let d = `M${x.toFixed(0)},${y.toFixed(0)}`
    const segments = 5 + Math.floor(rand() * 4)
    for (let s = 0; s < segments; s++) {
      const len = 60 + rand() * 110
      const a = angle + (rand() - 0.5) * 0.7
      x += Math.cos(a) * len
      y += Math.sin(a) * len
      d += ` L${x.toFixed(0)},${y.toFixed(0)}`
    }
    paths.push(d)
  }
  // Concentric shards between the rays.
  for (let ring = 1; ring <= Math.min(3, Math.ceil(count / 4)); ring++) {
    const r = 70 * ring + rand() * 30
    let d = ''
    for (let i = 0; i <= count; i++) {
      const a = (i / count) * Math.PI * 2
      const rr = r + (rand() - 0.5) * 28
      d += `${i === 0 ? 'M' : 'L'}${(cx + Math.cos(a) * rr).toFixed(0)},${(cy + Math.sin(a) * rr).toFixed(0)} `
    }
    paths.push(d)
  }
  return paths
}

export function Cracks({ intensity }: { intensity: number }) {
  const count = 4 + intensity * 3
  const paths = useMemo(() => crackPaths(count, 520, 380, 7 + intensity), [count, intensity])
  return (
    <svg className={styles.cracks} viewBox="0 0 1000 800" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      {paths.map((d, i) => (
        <g key={i}>
          <path d={d} className={styles.crackShadow} />
          <path d={d} className={styles.crack} style={{ '--i': i } as CSSProperties} />
        </g>
      ))}
    </svg>
  )
}

/** A repeating wavy band (period 1000) so the loop to -50% is seamless. */
function waveBand(top: number, amp: number): string {
  let d = `M0 ${top}`
  for (let x = 0; x < 2000; x += 250) {
    d += ` Q${x + 62} ${top - amp} ${x + 125} ${top} T${x + 250} ${top}`
  }
  return `${d} V200 H0 Z`
}

/** What reaches the street: a mud flow (huayco) or floodwater. */
function Ground({ kind, intensity }: { kind: 'mud' | 'water'; intensity: number }) {
  const style = { '--ground-h': `${10 + intensity * 3}vh` } as CSSProperties
  if (kind === 'mud') {
    return (
      <div className={`${styles.ground} ${styles.mud}`} style={style} data-testid="ground-mud">
        <svg viewBox="0 0 2000 200" preserveAspectRatio="none">
          <path d={waveBand(40, 26)} fill="#5a3a1e" />
          <path d={waveBand(70, 18)} fill="#7a4f28" opacity="0.9" />
          <path d={waveBand(110, 12)} fill="#4a2e17" />
          {[120, 380, 610, 870, 1120, 1380, 1610, 1870].map((x, i) => (
            <circle key={x} className={styles.rock} cx={x} cy={90 + (i % 3) * 25} r={10 + (i % 3) * 5} fill="#3b2a1a" />
          ))}
        </svg>
      </div>
    )
  }
  return (
    <div className={`${styles.ground} ${styles.water}`} style={style} data-testid="ground-water">
      <svg viewBox="0 0 2000 200" preserveAspectRatio="none">
        <path d={waveBand(30, 20)} fill="rgb(30 64 175 / 0.75)" />
        <path d={waveBand(60, 14)} fill="rgb(29 78 216 / 0.8)" />
        <path d={waveBand(30, 20).split(' V200')[0]} stroke="#bfdbfe" strokeWidth="4" fill="none" />
      </svg>
    </div>
  )
}

interface WeatherEffectsProps {
  atmosphere: Atmosphere
  paused: boolean
}

/**
 * Decorative night layer between the city picture and the content: sky (moon
 * or sun, stars, clouds), tint, particles, fog, lightning, frost, cracks and
 * what reaches the street, depending on the featured hazard or the real
 * weather. Everything is aria-hidden: the same information is in the page text.
 */
export function WeatherEffects({ atmosphere, paused }: WeatherEffectsProps) {
  const { mood, intensity, ground } = atmosphere
  const particles = PARTICLES[mood]
  const cloudy = mood === 'rain' || mood === 'storm' || mood === 'fog' || mood === 'ash'
  const showStars = !cloudy && mood !== 'fire'
  const showOrb = !cloudy
  const showClouds = mood === 'rain' || mood === 'storm' || mood === 'ash'
  const showBats = mood === 'calm' || mood === 'heat' || mood === 'quake'
  const showLeaves = mood === 'calm' || mood === 'heat'

  return (
    <div
      className={styles.root}
      data-mood={mood}
      data-intensity={intensity}
      data-paused={paused ? 'true' : 'false'}
      data-testid="weather-effects"
      aria-hidden="true"
    >
      <div className={styles.tint} />
      {showStars && <div className={styles.stars} />}
      {showOrb && <Orb hot={mood === 'heat' || mood === 'fire'} />}
      {showClouds && <CloudBand />}
      {showBats && !paused && <Bats />}
      {showLeaves && !paused && <Leaves />}
      <div className={`${styles.fog} ${styles.fogLow}`} />
      {mood === 'fog' && (
        <>
          <div className={`${styles.fog} ${styles.fog1}`} />
          <div className={`${styles.fog} ${styles.fog2}`} />
        </>
      )}
      {mood === 'quake' && <Cracks intensity={intensity} />}
      {(mood === 'heat' || mood === 'fire' || mood === 'ash') && <div className={styles.haze} />}
      {mood === 'cold' && <div className={styles.frost} />}
      {ground === 'snow' && <div className={styles.snowCover} data-testid="ground-snow" />}
      {(ground === 'mud' || ground === 'water') && <Ground kind={ground} intensity={intensity} />}
      {particles && (
        <ParticleCanvas kind={particles} intensity={intensity} paused={paused} className={styles.particles} />
      )}
      {(mood === 'storm' || (mood === 'rain' && intensity >= 3)) && !paused && <div className={styles.lightning} />}
    </div>
  )
}
