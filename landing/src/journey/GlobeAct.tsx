import { useFrame } from '@react-three/fiber'
import { useMemo, useRef, type ReactNode } from 'react'
import * as THREE from 'three'
import { Globe, GLOBE_RADIUS, latLonToVector, SITE_LAT, SITE_LON } from '../three/Globe'
import type { Anchor } from '../three/labels'
import { Satellite } from '../three/Satellite'
import { ScanBeam } from '../three/ScanBeam'
import type { Rig } from './rig'

const ORBIT_RADIUS = 14
const SATELLITES = 3
/** Rotation that brings the monitored region to face the camera. */
const FACE_SITE = THREE.MathUtils.degToRad(90 - (SITE_LON + 180))
const TILT_SITE = THREE.MathUtils.degToRad(SITE_LAT)

// Illustrative watch points; labels name a type of finding, not a real case.
const POINTS = {
  region: latLonToVector(SITE_LAT, SITE_LON, GLOBE_RADIUS + 0.05),
  change: latLonToVector(26.5, 74.5, GLOBE_RADIUS + 0.05),
  river: latLonToVector(25.2, 85.2, GLOBE_RADIUS + 0.05),
  south: latLonToVector(14.6, 76.6, GLOBE_RADIUS + 0.05),
  east: latLonToVector(21.6, 85.4, GLOBE_RADIUS + 0.05),
  west: latLonToVector(22.6, 71.2, GLOBE_RADIUS + 0.05),
}
export type GlobeLabelId = 'region' | 'change' | 'river'

export interface PointerState {
  x: number
  y: number
  spin: number
  velocity: number
}

interface Props {
  rig: Rig
  pointer: PointerState
  highDetail: boolean
  time: THREE.IUniform<number>
  anchors: Record<string, Anchor>
}

export function GlobeAct({ rig, pointer, highDetail, time, anchors }: Props) {
  const root = useRef<THREE.Group>(null)
  const spin = useRef<THREE.Group>(null)
  const satellites = useRef<Array<THREE.Group | null>>([])
  const beam = useRef<THREE.Group>(null)
  const pulse = useRef<THREE.Mesh>(null)
  const points = useRef<THREE.Group>(null)
  const beamIntensity = useMemo(() => ({ value: 0 }), [])
  const s = useMemo(
    () => ({ target: new THREE.Vector3(), sat: new THREE.Vector3(), dir: new THREE.Vector3(), p: new THREE.Vector3(), down: new THREE.Vector3(0, -1, 0), q: new THREE.Quaternion() }),
    [],
  )
  const orbit = useMemo(() => {
    // Inclined plane chosen so each pass crosses near the monitored region.
    const u = new THREE.Vector3(0.93, 0.34, -0.12).normalize()
    const forward = new THREE.Vector3(0.02, 0.22, 1).normalize()
    const v = forward.sub(u.clone().multiplyScalar(forward.dot(u))).normalize()
    return { u, v, quaternion: new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().makeBasis(u, v, new THREE.Vector3().crossVectors(u, v))) }
  }, [])

  useFrame((_, delta) => {
    if (!root.current || !spin.current) return
    root.current.visible = rig.ground < 0.5
    if (rig.ground >= 0.5) {
      for (const id of ['region', 'change', 'river']) anchors[id].opacity = () => 0
      return
    }
    const t = time.value
    const settle = 1 - rig.approach
    pointer.spin += pointer.velocity * delta
    pointer.velocity *= Math.exp(-delta * 2.2)
    if (rig.approach > 0.02) pointer.spin *= Math.exp(-delta * 5)
    root.current.rotation.x = TILT_SITE * (0.55 + 0.45 * rig.approach) + pointer.y * 0.06 * settle
    spin.current.rotation.y = FACE_SITE + (Math.sin(t * 0.12) * 0.16 - 0.08 + pointer.x * 0.1 + pointer.spin) * settle
    root.current.updateWorldMatrix(true, true)

    s.target.copy(POINTS.region).applyMatrix4(spin.current.matrixWorld)
    let best = -1
    let bestIndex = 0
    for (let i = 0; i < SATELLITES; i++) {
      const group = satellites.current[i]
      if (!group) continue
      const angle = t * 0.13 + 1.2 + (i / SATELLITES) * Math.PI * 2
      s.sat.copy(orbit.u).multiplyScalar(Math.cos(angle) * ORBIT_RADIUS).addScaledVector(orbit.v, Math.sin(angle) * ORBIT_RADIUS)
      group.position.copy(s.sat)
      s.dir.copy(s.target).sub(s.sat).normalize()
      group.quaternion.setFromUnitVectors(s.down, s.dir)
      group.rotateY(0.6)
      const facing = s.sat.normalize().dot(s.p.copy(s.target).normalize())
      group.scale.setScalar(0.36 * settle + 0.001)
      if (facing > best) {
        best = facing
        bestIndex = i
      }
    }
    const active = satellites.current[bestIndex]
    if (active && beam.current) {
      beam.current.position.copy(active.position)
      s.dir.copy(s.target).sub(active.position)
      const length = s.dir.length()
      beam.current.quaternion.setFromUnitVectors(s.down, s.dir.normalize())
      beam.current.scale.set(1, length, 1)
      beamIntensity.value = THREE.MathUtils.smoothstep(best, 0.5, 0.78) * settle
    }
    if (pulse.current) {
      const k = (t * 0.45) % 1
      pulse.current.scale.setScalar((0.4 + k * 1.5) * (1 - rig.approach * 0.75))
      points.current?.children.forEach((point) => point.scale.setScalar(1 - rig.approach * 0.75))
      ;(pulse.current.material as THREE.MeshBasicMaterial).opacity = (1 - k) * 0.8
    }
    for (const id of ['region', 'change', 'river'] as const) {
      const anchor = anchors[id]
      anchor.position.copy(POINTS[id]).applyMatrix4(spin.current.matrixWorld)
      const front = THREE.MathUtils.smoothstep(anchor.position.z / GLOBE_RADIUS, 0.25, 0.5)
      const alpha = front * rig.globeLabels
      anchor.opacity = () => alpha
    }
  })

  return (
    <group>
      <group ref={root}>
        <group ref={spin}>
          <Globe highDetail={highDetail} />
          <group ref={points}>
          {Object.entries(POINTS).map(([id, p]) => (
            <mesh key={id} position={p}>
              <sphereGeometry args={[id === 'region' ? 0.11 : 0.07, 12, 10]} />
              <meshBasicMaterial color={id === 'region' ? '#7dffe6' : id === 'change' ? '#ff8a3d' : '#ffc247'} toneMapped={false} />
            </mesh>
          ))}
          </group>
          <mesh ref={pulse} position={POINTS.region} onUpdate={(m) => m.lookAt(POINTS.region.clone().multiplyScalar(2))}>
            <ringGeometry args={[0.42, 0.47, 48]} />
            <meshBasicMaterial color="#00d6b2" transparent depthWrite={false} side={THREE.DoubleSide} toneMapped={false} />
          </mesh>
        </group>
      </group>
      <group visible>
        <OrbitContents rig={rig}>
          <mesh quaternion={orbit.quaternion}>
            <torusGeometry args={[ORBIT_RADIUS, 0.014, 6, 220]} />
            <meshBasicMaterial color="#38bdf8" transparent opacity={0.42} toneMapped={false} />
          </mesh>
          <mesh rotation={[1.2, 0.5, 0]}>
            <torusGeometry args={[ORBIT_RADIUS * 1.13, 0.01, 6, 220]} />
            <meshBasicMaterial color="#00d6b2" transparent opacity={0.16} toneMapped={false} />
          </mesh>
          {Array.from({ length: SATELLITES }, (_, i) => (
            <group key={i} ref={(g) => { satellites.current[i] = g }}>
              <Satellite />
            </group>
          ))}
          <group ref={beam}>
            <ScanBeam halfX={0.95} halfZ={0.95} intensity={beamIntensity} time={time} />
          </group>
        </OrbitContents>
      </group>
    </group>
  )
}

function OrbitContents({ rig, children }: { rig: Rig; children: ReactNode }) {
  const ref = useRef<THREE.Group>(null)
  useFrame(() => {
    if (ref.current) ref.current.visible = rig.ground < 0.5 && rig.approach < 0.85
  })
  return <group ref={ref}>{children}</group>
}
