export const SURVEYS = { earlier: 'Nov 2025', latest: 'Nov 2026' } as const

export type LayerId = 'terrain' | 'lease' | 'detections' | 'sand' | 'markers'
export type LayerState = Record<LayerId, boolean>

export const ALL_LAYERS: LayerState = { terrain: true, lease: true, detections: true, sand: true, markers: true }

export interface TwinMetrics {
  area: number
  depth: number
  volume: number
  confidence: number
}

/** Sample metrics for the pit outside the lease; `t` runs from the earlier to the latest survey. */
export function metricsAt(t: number): TwinMetrics {
  const scale = 0.4 + 0.6 * t
  return {
    area: 2.4 * scale ** 2,
    depth: 1.9 * scale,
    volume: 18450 * scale ** 3,
    confidence: 71.4 + 23.4 * t,
  }
}
