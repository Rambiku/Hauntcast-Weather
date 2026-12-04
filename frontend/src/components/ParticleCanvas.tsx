import { useEffect, useRef } from 'react'

export type ParticleKind = 'rain' | 'snow' | 'embers' | 'debris' | 'wisps' | 'ash'

interface ParticleCanvasProps {
  kind: ParticleKind
  /** 0–4. More particles and more speed at higher levels. */
  intensity: number
  paused: boolean
  className?: string
}

interface Particle {
  x: number
  y: number
  vx: number
  vy: number
  size: number
  life: number
  seed: number
}

const BASE_COUNT: Record<ParticleKind, number> = {
  rain: 140,
  snow: 90,
  embers: 55,
  debris: 45,
  wisps: 34,
  ash: 50,
}

function spawn(kind: ParticleKind, w: number, h: number, power: number, anywhere: boolean): Particle {
  const r = Math.random
  const p: Particle = { x: r() * w, y: anywhere ? r() * h : -20, vx: 0, vy: 0, size: 1, life: r(), seed: r() * 1000 }
  switch (kind) {
    case 'rain':
      p.vx = -1.6 - power * 0.9
      p.vy = 11 + r() * 6 + power * 2.5
      p.size = 10 + r() * 14 + power * 3
      break
    case 'snow':
      p.vx = -0.4 + r() * 0.8
      p.vy = 0.6 + r() * 1.2 + power * 0.25
      p.size = 1.2 + r() * 2.6
      break
    case 'embers':
      if (!anywhere) p.y = h + 20
      p.vx = -0.5 + r() * 1
      p.vy = -(0.8 + r() * 1.6 + power * 0.4)
      p.size = 1.2 + r() * 2.4
      break
    case 'ash':
      p.vx = -0.3 + r() * 0.6
      p.vy = 0.25 + r() * 0.5
      p.size = 1 + r() * 2
      break
    case 'debris':
      p.x = anywhere ? r() * w : w + 30
      p.y = r() * h
      p.vx = -(6 + r() * 6 + power * 2.5)
      p.vy = -1 + r() * 2
      p.size = 3 + r() * 5
      break
    case 'wisps':
      p.y = h * (0.35 + r() * 0.6)
      p.vx = -0.25 + r() * 0.5
      p.vy = -0.15 + r() * 0.3
      p.size = 2 + r() * 2.5
      break
  }
  return p
}

function draw(ctx: CanvasRenderingContext2D, kind: ParticleKind, parts: Particle[], t: number) {
  for (const p of parts) {
    switch (kind) {
      case 'rain': {
        ctx.strokeStyle = 'rgba(190, 210, 255, 0.38)'
        ctx.lineWidth = 1.2
        ctx.beginPath()
        ctx.moveTo(p.x, p.y)
        ctx.lineTo(p.x + p.vx * (p.size / p.vy), p.y + p.size)
        ctx.stroke()
        break
      }
      case 'snow':
      case 'ash': {
        ctx.fillStyle = kind === 'snow' ? 'rgba(235, 245, 255, 0.85)' : 'rgba(200, 190, 180, 0.55)'
        ctx.beginPath()
        ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2)
        ctx.fill()
        break
      }
      case 'embers': {
        const flicker = 0.55 + 0.45 * Math.sin(t / 120 + p.seed)
        ctx.fillStyle = `rgba(255, ${Math.round(120 + 80 * flicker)}, 40, ${0.5 + 0.45 * flicker})`
        ctx.shadowColor = 'rgba(255, 110, 20, 0.9)'
        ctx.shadowBlur = 8
        ctx.beginPath()
        ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2)
        ctx.fill()
        ctx.shadowBlur = 0
        break
      }
      case 'debris': {
        ctx.save()
        ctx.translate(p.x, p.y)
        ctx.rotate(t / 160 + p.seed)
        ctx.fillStyle = p.seed % 2 > 1 ? 'rgba(120, 72, 30, 0.8)' : 'rgba(70, 90, 40, 0.75)'
        ctx.beginPath()
        ctx.ellipse(0, 0, p.size, p.size / 2.4, 0, 0, Math.PI * 2)
        ctx.fill()
        ctx.restore()
        break
      }
      case 'wisps': {
        const glow = 0.35 + 0.65 * Math.abs(Math.sin(t / 900 + p.seed))
        ctx.fillStyle = `rgba(255, 176, 80, ${0.25 + 0.6 * glow})`
        ctx.shadowColor = 'rgba(255, 140, 40, 0.95)'
        ctx.shadowBlur = 14
        ctx.beginPath()
        ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2)
        ctx.fill()
        ctx.shadowBlur = 0
        break
      }
    }
  }
}

function step(kind: ParticleKind, parts: Particle[], w: number, h: number, power: number, t: number) {
  for (let i = 0; i < parts.length; i++) {
    const p = parts[i]
    p.x += p.vx + (kind === 'snow' || kind === 'ash' ? Math.sin(t / 900 + p.seed) * 0.35 : 0)
    p.y += p.vy + (kind === 'wisps' ? Math.sin(t / 700 + p.seed) * 0.25 : 0)
    const out = p.y > h + 30 || p.y < -40 || p.x < -40 || p.x > w + 40
    if (out) parts[i] = spawn(kind, w, h, power, kind === 'wisps')
  }
}

/** jsdom has no canvas; tests render the element but never draw. */
const canDraw = () => typeof navigator !== 'undefined' && !navigator.userAgent.includes('jsdom')

/** Decorative weather particles drawn on a full-screen canvas. */
export function ParticleCanvas({ kind, intensity, paused, className }: ParticleCanvasProps) {
  const ref = useRef<HTMLCanvasElement>(null)

  useEffect(() => {
    const canvas = ref.current
    if (!canvas || !canDraw()) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return

    const power = Math.max(0, Math.min(4, intensity))
    let w = 0
    let h = 0
    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2)
      w = window.innerWidth
      h = window.innerHeight
      canvas.width = w * dpr
      canvas.height = h * dpr
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    }
    resize()

    const count = Math.round(BASE_COUNT[kind] * (0.45 + power * 0.32) * (w < 600 ? 0.6 : 1))
    const parts = Array.from({ length: count }, () => spawn(kind, w, h, power, true))

    let frame = 0
    const render = (t: number) => {
      ctx.clearRect(0, 0, w, h)
      draw(ctx, kind, parts, t)
    }

    if (paused) {
      render(0)
    } else {
      const loop = (t: number) => {
        step(kind, parts, w, h, power, t)
        render(t)
        frame = requestAnimationFrame(loop)
      }
      frame = requestAnimationFrame(loop)
    }

    const onResize = () => {
      resize()
      if (paused) render(0)
    }
    window.addEventListener('resize', onResize)
    return () => {
      cancelAnimationFrame(frame)
      window.removeEventListener('resize', onResize)
    }
  }, [kind, intensity, paused])

  return <canvas ref={ref} className={className} aria-hidden="true" />
}
