import { PerformanceMonitor, Stars } from '@react-three/drei'
import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { Suspense, useEffect, useMemo, useState } from 'react'
import * as THREE from 'three'
import type { QualityTier } from '../lib/capability'
import type { LabelLayer } from '../three/labelLayer'
import { LabelProjector, type Anchor } from '../three/labels'
import { configureRenderer } from '../three/renderer'
import { createSiteUniforms, disposeSiteUniforms } from '../three/siteUniforms'
import { StudioLight } from '../three/StudioLight'
import { CloudVeil } from './CloudVeil'
import { GlobeAct, type PointerState } from './GlobeAct'
import { createGroundAnchors, GroundAct } from './GroundAct'
import type { Rig } from './rig'

export interface JourneyCanvasProps {
  rig: Rig
  labels: LabelLayer
  pointer: PointerState
  tier: QualityTier
  active: boolean
  onReady: () => void
}

function CameraRig({ rig, pointer }: { rig: Rig; pointer: PointerState }) {
  const look = useMemo(() => new THREE.Vector3(), [])
  useFrame(({ camera, size }) => {
    const cam = camera as THREE.PerspectiveCamera
    const aspect = size.width / size.height
    const portrait = aspect < 1
    let fov = 38
    if (rig.ground < 0.5) {
      // Fit the globe beside the copy when wide, below it when tall.
      const far = portrait ? 25 / Math.max(aspect, 0.42) + 6 : 35
      const distance = THREE.MathUtils.lerp(far, GROUND_SKIM, rig.approach)
      const x = portrait ? 0 : -Math.min(11.5, 6.4 * aspect) * rig.offset
      const y = portrait ? 13.4 * rig.offset : 0.4 * rig.offset
      cam.position.set(x, y, distance)
      look.set(x, y, 0)
    } else {
      fov = portrait ? 56 : aspect < 1.5 ? 44 : 38
      // A tall screen cannot hold the whole site, so it pans with the satellite.
      const follow = portrait ? THREE.MathUtils.clamp(rig.scanX, -24, 26) * 0.5 * rig.beam : 0
      cam.position.set(rig.camX + follow + pointer.x * 1.1, rig.camY - pointer.y * 0.6, rig.camZ)
      look.set(rig.lookX + follow, rig.lookY, rig.lookZ)
    }
    if (cam.fov !== fov) {
      cam.fov = fov
      cam.updateProjectionMatrix()
    }
    cam.lookAt(look)
  }, -1)
  return null
}
const GROUND_SKIM = 15.5

function Scene({ rig, labels, pointer, tier, onReady }: Omit<JourneyCanvasProps, 'active'>) {
  const uniforms = useMemo(() => createSiteUniforms(), [])
  const anchors = useMemo<Record<string, Anchor>>(() => {
    const blank = (): Anchor => ({ position: new THREE.Vector3(), opacity: () => 0 })
    return { region: blank(), change: blank(), river: blank(), ...createGroundAnchors(rig) }
  }, [rig])
  useEffect(() => () => disposeSiteUniforms(uniforms), [uniforms])
  const { gl, scene, camera } = useThree()
  useEffect(() => {
    // Compile the hidden terrain shaders now, not when the camera first reaches them.
    let live = true
    void gl.compileAsync(scene, camera).then(() => { if (live) onReady() })
    return () => { live = false }
  }, [gl, scene, camera, onReady])
  useFrame((_, delta) => {
    uniforms.uTime.value += Math.min(delta, 0.1)
  }, -2)
  return (
    <>
      <CameraRig rig={rig} pointer={pointer} />
      <StudioLight />
      <StarField rig={rig} />
      <GlobeAct rig={rig} pointer={pointer} highDetail={tier === 'high'} time={uniforms.uTime} anchors={anchors} />
      <GroundAct rig={rig} uniforms={uniforms} tier={tier} />
      <CloudVeil rig={rig} noise={uniforms.uNoise} time={uniforms.uTime} />
      <LabelProjector layer={labels} anchors={anchors} />
    </>
  )
}

function StarField({ rig }: { rig: Rig }) {
  const [group, setGroup] = useState<THREE.Group | null>(null)
  useFrame(() => {
    if (group) group.visible = rig.ground < 0.5
  })
  return (
    <group ref={setGroup}>
      <Stars radius={90} depth={40} count={1400} factor={3.2} saturation={0} fade speed={0.4} />
    </group>
  )
}

export default function JourneyCanvas({ active, tier, ...scene }: JourneyCanvasProps) {
  const ceiling = tier === 'high' ? 1.75 : 1.5
  const [dpr, setDpr] = useState(Math.min(ceiling, window.devicePixelRatio))
  return (
    <Canvas
      frameloop={active ? 'always' : 'never'}
      dpr={dpr}
      camera={{ fov: 38, near: 0.5, far: 260, position: [0, 0, 35] }}
      gl={{ antialias: true, powerPreference: 'high-performance' }}
      onCreated={({ gl }) => {
        configureRenderer(gl)
        gl.setClearColor('#07111F')
      }}
      aria-hidden
    >
      <PerformanceMonitor onDecline={() => setDpr(1)} onIncline={() => setDpr(Math.min(ceiling, window.devicePixelRatio))} flipflops={2} onFallback={() => setDpr(1)} />
      <Suspense fallback={null}>
        <Scene tier={tier} {...scene} />
      </Suspense>
    </Canvas>
  )
}
