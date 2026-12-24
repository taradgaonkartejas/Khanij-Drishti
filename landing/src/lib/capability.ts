export type QualityTier = 'high' | 'low'

export interface Capability {
  webgl: boolean
  tier: QualityTier
}

/** `?webgl=off` forces the fallback so it can be checked on any machine. */
function detectWebGL(): boolean {
  if (new URLSearchParams(window.location.search).get('webgl') === 'off') return false
  try {
    const gl = document.createElement('canvas').getContext('webgl2')
    if (!gl) return false
    gl.getExtension('WEBGL_lose_context')?.loseContext()
    return true
  } catch {
    return false
  }
}

function detectTier(): QualityTier {
  const memory = (navigator as Navigator & { deviceMemory?: number }).deviceMemory ?? 8
  const cores = navigator.hardwareConcurrency ?? 8
  const small = window.matchMedia('(max-width: 767px)').matches
  return small || memory <= 4 || cores <= 4 ? 'low' : 'high'
}

let cached: Capability | null = null

export function getCapability(): Capability {
  cached ??= { webgl: detectWebGL(), tier: detectTier() }
  return cached
}
