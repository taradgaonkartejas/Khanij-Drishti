import { useFrame } from '@react-three/fiber'
import { useEffect, useMemo, useRef } from 'react'
import * as THREE from 'three'
import { buildField, LATEST, NATURAL, REGIONS, drapeHeight, type Extent } from '../terrain/field'
import type { QualityTier } from '../lib/capability'
import type { Anchor } from '../three/labels'
import { Satellite } from '../three/Satellite'
import { ScanBeam } from '../three/ScanBeam'
import { createOverlayUniforms, SiteOverlays } from '../three/SiteOverlays'
import { Backdrop } from '../three/Backdrop'
import type { SiteUniforms } from '../three/siteUniforms'
import { TerrainMesh } from '../three/TerrainMesh'
import { Trees } from '../three/Trees'
import type { Rig } from './rig'
import { Vehicles } from './Vehicles'

const EXTENT: Extent = { minX: -54, maxX: 54, minZ: -38, maxZ: 36 }
const TRACK_Z = -1

const above = (x: number, z: number, lift: number) => new THREE.Vector3(x, Math.max(0, drapeHeight(x, z, LATEST)) + lift, z)

/** Points in the scene that DOM labels attach to. */
export function createGroundAnchors(rig: Rig): Record<string, Anchor> {
  const { westPit, excursion, sandWest, sandEast } = REGIONS
  const after = (x: number) => THREE.MathUtils.smoothstep(rig.scanX, x + 2, x + 9)
  const at = (r: { cx: number; cz: number; rz: number }) => above(r.cx, r.cz - r.rz * 0.2, 1.6)
  return {
    westPit: { position: at(westPit), opacity: () => rig.markers * after(westPit.cx) * (1 - rig.focus) },
    sandWest: { position: at(sandWest), opacity: () => rig.markers * after(sandWest.cx) * (1 - rig.focus) },
    sandEast: { position: at(sandEast), opacity: () => rig.markers * after(sandEast.cx) * (1 - rig.focus) },
    excursion: { position: at(excursion), opacity: () => rig.markers * after(excursion.cx) },
    coordA: { position: above(-16, 0, 0.1), opacity: () => rig.coordinates * after(-16) * (1 - rig.focus) },
    coordB: { position: above(0, -16, 0.1), opacity: () => rig.coordinates * after(0) * (1 - rig.focus) },
    coordC: { position: above(24, 0, 0.1), opacity: () => rig.coordinates * after(24) * (1 - rig.focus) },
    coordD: { position: above(8, 8, 0.1), opacity: () => rig.coordinates * after(8) },
  }
}

export function GroundAct({ rig, uniforms, tier }: { rig: Rig; uniforms: SiteUniforms; tier: QualityTier }) {
  const root = useRef<THREE.Group>(null)
  const satellite = useRef<THREE.Group>(null)
  const beamScale = useRef<THREE.Group>(null)
  const high = tier === 'high'
  const field = useMemo(() => buildField(EXTENT, high ? 290 : 180, high ? 200 : 124, NATURAL, LATEST), [high])
  const overlays = useMemo(() => createOverlayUniforms(), [])
  const beam = useMemo(() => ({ value: 0 }), [])

  useEffect(() => {
    uniforms.uUseScan.value = 1
    uniforms.uSwath.value.z = TRACK_Z
  }, [uniforms])

  useFrame(() => {
    if (!root.current || !satellite.current || !beamScale.current) return
    root.current.visible = rig.ground >= 0.5
    if (rig.ground < 0.5) return
    uniforms.uScanX.value = rig.scanX
    uniforms.uScanGlow.value = rig.beam
    uniforms.uGrid.value = rig.grid
    uniforms.uContour.value = rig.contour
    uniforms.uDetect.value = rig.detect
    uniforms.uDetectSand.value = rig.sand
    uniforms.uDim.value = rig.dim
    beam.value = rig.beam

    const pairs = [
      [overlays.westPit, rig.drawWest], [overlays.mainPit, rig.drawMain], [overlays.excursion, rig.drawExcursion],
      [overlays.sandWest, rig.drawSandWest], [overlays.sandEast, rig.drawSandEast],
    ] as const
    for (const [u, value] of pairs) {
      u.draw.value = value
      u.opacity.value = value > 0 ? 1 : 0
    }
    overlays.lease.draw.value = rig.lease
    overlays.lease.opacity.value = rig.leaseOpacity

    satellite.current.position.set(rig.scanX, rig.satelliteY + Math.sin(uniforms.uTime.value * 0.9) * 0.12, TRACK_Z)
    satellite.current.visible = Math.abs(rig.scanX) < 56
    beamScale.current.scale.y = satellite.current.position.y + 3
  })

  return (
    <group ref={root}>
      <Backdrop horizon={0.86} />
      <TerrainMesh field={field} uniforms={uniforms} />
      <Trees count={high ? 3600 : 1100} detail={high ? 1 : 0} extent={{ minX: -46, maxX: 46, minZ: -30, maxZ: 32 }} stateA={NATURAL} stateB={LATEST} uniforms={uniforms} />
      <SiteOverlays uniforms={uniforms} overlays={overlays} stateA={NATURAL} stateB={LATEST} />
      <Vehicles visibleUpTo={() => rig.scanX} />
      <group ref={satellite}>
        <group rotation={[0.16, 0.95, 0.06]} scale={1.3}>
          <Satellite />
        </group>
        <group ref={beamScale} position-y={-1.2}>
          <ScanBeam halfX={4.6} halfZ={13} intensity={beam} time={uniforms.uTime} />
        </group>
      </group>
    </group>
  )
}
