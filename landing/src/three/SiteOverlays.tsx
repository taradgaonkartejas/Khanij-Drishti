import { useMemo } from 'react'
import type * as THREE from 'three'
import { LEASE, REGIONS, regionOutline, type RegionId, type SiteState } from '../terrain/field'
import { densify, DrapedLine } from './DrapedLine'
import type { SiteUniforms } from './siteUniforms'

type Num = THREE.IUniform<number>

export interface OverlayUniforms {
  mainPit: { draw: Num; opacity: Num }
  excursion: { draw: Num; opacity: Num }
  westPit: { draw: Num; opacity: Num }
  sandWest: { draw: Num; opacity: Num }
  sandEast: { draw: Num; opacity: Num }
  lease: { draw: Num; opacity: Num }
}

export function createOverlayUniforms(draw = 0): OverlayUniforms {
  const make = () => ({ draw: { value: draw }, opacity: { value: draw } })
  return { mainPit: make(), excursion: make(), westPit: make(), sandWest: make(), sandEast: make(), lease: make() }
}

const STYLE: Record<RegionId, { color: string; pad: number; state: (s: SiteState) => number }> = {
  mainPit: { color: '#ff8a3d', pad: 0.45, state: (s) => s.mainPit },
  excursion: { color: '#ff3b30', pad: 0.5, state: (s) => s.excursion },
  westPit: { color: '#ff5a2c', pad: 0.45, state: (s) => s.westPit },
  sandWest: { color: '#ffc247', pad: 0.35, state: (s) => s.sand },
  sandEast: { color: '#ffc247', pad: 0.35, state: (s) => s.sand },
}

interface Props {
  uniforms: SiteUniforms
  overlays: OverlayUniforms
  stateA: SiteState
  stateB: SiteState
}

/** Detection outlines and the registered lease boundary. */
export function SiteOverlays({ uniforms, overlays, stateA, stateB }: Props) {
  const outlines = useMemo(
    () =>
      (Object.keys(STYLE) as RegionId[]).map((id) => {
        const { color, pad, state } = STYLE[id]
        return {
          id,
          color,
          a: regionOutline(REGIONS[id], state(stateA), state(stateA) > 0 ? pad : 0, 150),
          b: regionOutline(REGIONS[id], state(stateB), pad, 150),
        }
      }),
    [stateA, stateB],
  )
  const lease = useMemo(() => densify(LEASE), [])
  const shared = { stateA, stateB, uniforms }
  return (
    <>
      {outlines.map(({ id, color, a, b }) => (
        <DrapedLine
          key={id}
          {...shared}
          pathA={a}
          pathB={b}
          color={color}
          width={id === 'excursion' ? 1 : 0.85}
          dash={id.startsWith('sand') ? 1.1 : 0}
          draw={overlays[id].draw}
          opacity={overlays[id].opacity}
        />
      ))}
      <DrapedLine {...shared} pathA={lease} pathB={lease} color="#38e8ff" width={0.7} draw={overlays.lease.draw} opacity={overlays.lease.opacity} />
      <DrapedLine {...shared} pathA={lease} pathB={lease} color="#38bdf8" wall={1.5} draw={overlays.lease.draw} opacity={overlays.lease.opacity} />
    </>
  )
}
