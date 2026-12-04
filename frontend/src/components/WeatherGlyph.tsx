import { useId, type CSSProperties } from 'react'
import styles from './WeatherGlyph.module.css'

type GlyphKind = 'clear' | 'partly' | 'cloudy' | 'fog' | 'rain' | 'snow' | 'storm'

/** Groups WMO weather codes into the few pictures we draw. */
function glyphKind(code: number | null): GlyphKind {
  if (code === null) return 'cloudy'
  if (code <= 1) return 'clear'
  if (code === 2) return 'partly'
  if (code === 45 || code === 48) return 'fog'
  if ((code >= 71 && code <= 77) || code === 85 || code === 86) return 'snow'
  if (code >= 95) return 'storm'
  if ((code >= 51 && code <= 67) || (code >= 80 && code <= 82)) return 'rain'
  return 'cloudy'
}

const CLOUD = 'M18 50 H46 A10 10 0 0 0 46 30 A13 13 0 0 0 22 31 A10 10 0 0 0 18 50 Z'

function Sun({ cx, cy, r }: { cx: number; cy: number; r: number }) {
  return (
    <g>
      <g className={styles.rays} stroke="#ffc54d" strokeWidth="3" strokeLinecap="round">
        {Array.from({ length: 8 }, (_, i) => {
          const a = (i / 8) * Math.PI * 2
          return (
            <line
              key={i}
              x1={cx + Math.cos(a) * (r + 4)}
              y1={cy + Math.sin(a) * (r + 4)}
              x2={cx + Math.cos(a) * (r + 9)}
              y2={cy + Math.sin(a) * (r + 9)}
            />
          )
        })}
      </g>
      <circle cx={cx} cy={cy} r={r} fill="#ffc54d" />
    </g>
  )
}

function Moon({ cx, cy, r, id }: { cx: number; cy: number; r: number; id: string }) {
  return (
    <g>
      <mask id={id}>
        <rect width="64" height="64" fill="white" />
        <circle cx={cx + r * 0.6} cy={cy - r * 0.45} r={r * 0.85} fill="black" />
      </mask>
      <circle cx={cx} cy={cy} r={r} fill="#f3ead0" mask={`url(#${id})`} />
    </g>
  )
}

interface WeatherGlyphProps {
  code: number | null
  isDay: boolean | null
}

/** Small animated picture of the current sky. Decorative: the condition is also written out. */
export function WeatherGlyph({ code, isDay }: WeatherGlyphProps) {
  const kind = glyphKind(code)
  const maskId = `moon-${useId().replace(/:/g, '')}`
  const day = isDay !== false
  const light = day ? <Sun cx={22} cy={22} r={9} /> : <Moon cx={22} cy={22} r={11} id={maskId} />

  if (kind === 'clear') {
    return (
      <svg className={styles.glyph} viewBox="0 0 64 64" aria-hidden="true" data-glyph={kind}>
        {day ? <Sun cx={32} cy={32} r={13} /> : <Moon cx={32} cy={32} r={17} id={maskId} />}
      </svg>
    )
  }

  const cloudFill = kind === 'storm' ? '#5b6474' : kind === 'rain' ? '#aab6c6' : '#dfe6ee'

  return (
    <svg className={styles.glyph} viewBox="0 0 64 64" aria-hidden="true" data-glyph={kind}>
      {kind === 'partly' && light}
      {/* The CSS animation would replace a transform attribute, so they sit on separate groups. */}
      <g transform={kind === 'partly' ? 'translate(6 4)' : undefined}>
        <g className={styles.drift}>
          <path d={CLOUD} fill={cloudFill} />
        </g>
      </g>
      {kind === 'rain' &&
        [24, 32, 40].map((x, i) => (
          <line
            key={x}
            className={styles.drop}
            style={{ '--i': i } as CSSProperties}
            x1={x}
            y1="54"
            x2={x - 2}
            y2="60"
            stroke="#7cb7ff"
            strokeWidth="3"
            strokeLinecap="round"
          />
        ))}
      {kind === 'snow' &&
        [24, 32, 40].map((x, i) => (
          <circle
            key={x}
            className={styles.flake}
            style={{ '--i': i } as CSSProperties}
            cx={x}
            cy="57"
            r="2.4"
            fill="#eef7ff"
          />
        ))}
      {kind === 'fog' && (
        <g stroke="#cfd5dc" strokeWidth="3" strokeLinecap="round" className={styles.drift}>
          <line x1="14" y1="55" x2="44" y2="55" />
          <line x1="22" y1="61" x2="52" y2="61" />
        </g>
      )}
      {kind === 'storm' && (
        <path className={styles.bolt} d="M34 46 L26 57 H32 L28 64 L40 52 H34 L38 46 Z" fill="#ffd54a" />
      )}
    </svg>
  )
}
