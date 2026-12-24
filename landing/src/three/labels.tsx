import { useFrame } from '@react-three/fiber'
import { useMemo } from 'react'
import * as THREE from 'three'
import type { LabelLayer } from './labelLayer'

export interface Anchor {
  position: THREE.Vector3
  /** 0..1, read every frame. */
  opacity: () => number
}

export function LabelProjector({ layer, anchors }: { layer: LabelLayer; anchors: Record<string, Anchor> }) {
  const v = useMemo(() => new THREE.Vector3(), [])
  useFrame(({ camera, size }) => {
    for (const id in anchors) {
      const element = layer.get(id)
      if (!element) continue
      const { position, opacity } = anchors[id]
      let alpha = opacity()
      if (alpha > 0.01) {
        v.copy(position).project(camera)
        if (v.z > 1 || Math.abs(v.x) > 1.05 || Math.abs(v.y) > 1.05) alpha = 0
        else {
          const x = ((v.x + 1) / 2) * size.width
          const y = ((1 - v.y) / 2) * size.height
          element.style.transform = `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0)`
        }
      }
      element.style.opacity = alpha > 0.01 ? alpha.toFixed(3) : '0'
      element.style.visibility = alpha > 0.01 ? 'visible' : 'hidden'
    }
  })
  return null
}
