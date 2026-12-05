// Deployment files: Vercel settings must stay what the runbook (docs/deployment.md) says.
// Files are imported through Vite (json / ?raw), so no Node typings are needed.
import { describe, expect, it } from 'vitest'
import packageJson from '../package.json'
import vercel from '../vercel.json'
import clientSource from './api/client.ts?raw'
import viteConfig from '../vite.config.ts?raw'

describe('Vercel configuration (frontend/vercel.json)', () => {
  it('installs with npm ci, builds with npm run build and serves dist', () => {
    expect(vercel.installCommand).toBe('npm ci')
    expect(vercel.buildCommand).toBe('npm run build')
    expect(vercel.outputDirectory).toBe('dist')
    expect(vercel.framework).toBe('vite')
  })

  it('falls back to index.html so /scenes and /alert/:id work after a reload', () => {
    expect(vercel.rewrites).toContainEqual({ source: '/(.*)', destination: '/index.html' })
  })

  it('does not rewrite the API (the frontend only calls the Render origin)', () => {
    expect(vercel.rewrites.some((rule) => rule.source.includes('api'))).toBe(false)
  })
})

describe('Node and environment', () => {
  it('requires Node 24.x', () => {
    expect(packageJson.engines).toEqual({ node: '24.x' })
  })


  it('keeps the local proxy and the real API switch', () => {
    expect(viteConfig).toContain("'/api'")
    expect(viteConfig).toContain('http://localhost:8000')
    expect(clientSource).toMatch(/export const USE_MOCK = false/)
  })

  it('never reads a Supabase key in the frontend sources', () => {
    expect(`${clientSource}\n${viteConfig}`).not.toMatch(/SUPABASE|service_role|sb_secret/i)
  })
})