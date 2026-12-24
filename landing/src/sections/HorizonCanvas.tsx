import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { useEffect, useMemo, type RefObject } from 'react'
import type * as THREE from 'three'
import type { QualityTier } from '../lib/capability'
import { ScrollTrigger } from '../lib/scroll'
import { buildField, LATEST, NATURAL } from '../terrain/field'
import { Backdrop } from '../three/Backdrop'
import { configureRenderer } from '../three/renderer'
import { createSiteUniforms, disposeSiteUniforms } from '../three/siteUniforms'
import { TerrainMesh } from '../three/TerrainMesh'

interface Props {
  active: boolean
  tier: QualityTier
  still: boolean
  trigger: RefObject<HTMLElement | null>
}

/** Dark survey terrain. Scroll lowers the camera and drives the scan across it. */
function Horizon({ still, tier, trigger }: Omit<Props, 'active'>) {
  const uniforms = useMemo(() => {
    const u = createSiteUniforms()
    u.uUseScan.value = 1
    u.uSurface.value = 0.12
    u.uContour.value = 1.1
    u.uGrid.value = 0.8
    u.uDetect.value = 1
    u.uDetectSand.value = 1
    u.uScanGlow.value = 0.9
    u.uSwath.value.set(3, 30, 0)
    return u
  }, [])
  const field = useMemo(() => buildField({ minX: -54, maxX: 54, minZ: -38, maxZ: 36 }, tier === 'high' ? 200 : 140, tier === 'high' ? 138 : 96, NATURAL, LATEST), [tier])
  const progress = useMemo(() => ({ value: still ? 0.7 : 0 }), [still])
  const camera = useThree((state) => state.camera) as THREE.PerspectiveCamera

  useEffect(() => () => disposeSiteUniforms(uniforms), [uniforms])
  useEffect(() => {
    if (still) return
    const st = ScrollTrigger.create({
      trigger: trigger.current,
      start: 'top bottom',
      end: 'bottom bottom',
      onUpdate: (self) => { progress.value = self.progress },
    })
    progress.value = st.progress
    return () => st.kill()
  }, [progress, still, trigger])

  useFrame(({ size }, delta) => {
    uniforms.uTime.value += delta
    const drift = still ? 0 : Math.sin(uniforms.uTime.value * 0.1) * 3
    const goal = -46 + progress.value * 62
    uniforms.uScanX.value += (goal + drift * 1.5 - uniforms.uScanX.value) * (still ? 1 : Math.min(1, delta * 4))
    const portrait = size.width < size.height
    camera.position.set(drift, 24 - progress.value * 12, 44 - progress.value * 6)
    camera.lookAt(drift * 0.5, portrait ? 12 : 13 - progress.value * 1.5, -10)
  })
  return (
    <>
      <Backdrop horizon={0.52} strength={1.2} />
      <TerrainMesh field={field} uniforms={uniforms} />
    </>
  )
}

export default function HorizonCanvas({ active, ...props }: Props) {
  return (
    <Canvas frameloop={active ? (props.still ? 'demand' : 'always') : 'never'} dpr={[1, 1.4]} camera={{ fov: 46, near: 0.5, far: 260 }} onCreated={({ gl }) => configureRenderer(gl)}>
      <Horizon {...props} />
    </Canvas>
  )
}
