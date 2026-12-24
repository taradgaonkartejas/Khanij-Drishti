import { useEffect, useRef } from 'react'
import { useNearViewport } from '../hooks/useNearViewport'
import { LEASE, REGIONS, regionOutline, type Extent, type RegionId, type SiteState } from '../terrain/field'
import { shadeSite } from '../terrain/shade'

const cache = new Map<string, ImageData>()

const COLORS: Record<RegionId, string> = {
  mainPit: '#ff8a3d',
  excursion: '#ff4d3d',
  westPit: '#ff6a4d',
  sandWest: '#ffc247',
  sandEast: '#ffc247',
}

interface Props {
  extent: Extent
  state: SiteState
  detections?: RegionId[]
  lease?: boolean
  /** Horizontal pixels to compute; the picture is scaled up from this. */
  resolution?: number
  label: string
  className?: string
}

/** Top-down map drawn from the same terrain function as the 3D scenes. */
export function SiteMap({ extent, state, detections = [], lease = false, resolution = 300, label, className = '' }: Props) {
  const wrapper = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const near = useNearViewport(wrapper, { margin: '600px', once: true })
  const w = extent.maxX - extent.minX
  const h = extent.maxZ - extent.minZ
  const height = Math.round((resolution * h) / w)
  const key = JSON.stringify([extent, state, resolution])

  useEffect(() => {
    if (!near) return
    const paint = () => {
      const image = cache.get(key) ?? shadeSite(resolution, height, extent, state)
      cache.set(key, image)
      canvas.current?.getContext('2d')?.putImageData(image, 0, 0)
    }
    const id = window.setTimeout(paint, 30)
    return () => window.clearTimeout(id)
    // `key` covers extent, state and resolution by value.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [near, key, height])

  const path = (points: ReadonlyArray<readonly [number, number]>) =>
    `M${points.map(([x, z]) => `${(x - extent.minX).toFixed(2)} ${(z - extent.minZ).toFixed(2)}`).join('L')}Z`

  return (
    <div ref={wrapper} role="img" aria-label={label} className={`relative overflow-hidden bg-surface ${className}`}>
      <canvas ref={canvas} width={resolution} height={height} className="absolute inset-0 size-full object-cover" />
      <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="xMidYMid slice" className="absolute inset-0 size-full" aria-hidden>
        {lease && <path d={path(LEASE)} fill="#38bdf8" fillOpacity="0.07" stroke="#5fe3ff" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />}
        {detections.map((id) => (
          <path
            key={id}
            d={path(regionOutline(REGIONS[id], 1, 0.4, 70))}
            fill={COLORS[id]}
            fillOpacity="0.2"
            stroke={COLORS[id]}
            strokeWidth="2"
            strokeDasharray={id.startsWith('sand') ? '5 4' : undefined}
            vectorEffect="non-scaling-stroke"
          />
        ))}
      </svg>
    </div>
  )
}
