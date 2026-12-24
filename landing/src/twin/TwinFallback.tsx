import { EARLIER, LATEST, type Extent, type RegionId } from '../terrain/field'
import { SiteMap } from '../ui/SiteMap'
import type { LayerState } from './model'

const EXTENT: Extent = { minX: -30, maxX: 33, minZ: -20, maxZ: 22 }

/** Flat map version of the twin for browsers without WebGL. */
export function TwinFallback({ layers, survey }: { layers: LayerState; survey: number }) {
  const latest = survey >= 0.5
  const detections: RegionId[] = [
    ...(layers.detections && latest ? (['mainPit', 'excursion', 'westPit'] as const) : []),
    ...(layers.sand && latest ? (['sandWest', 'sandEast'] as const) : []),
  ]
  return (
    <SiteMap
      extent={EXTENT}
      state={latest ? LATEST : EARLIER}
      detections={detections}
      lease={layers.lease}
      resolution={520}
      label={`Map of the site at the ${latest ? 'latest' : 'earlier'} survey`}
      className={`size-full transition-opacity ${layers.terrain ? '' : 'opacity-60 grayscale'}`}
    />
  )
}
