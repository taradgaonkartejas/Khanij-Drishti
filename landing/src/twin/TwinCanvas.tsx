import { OrbitControls } from '@react-three/drei'
import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { useEffect, useMemo, useRef, type ElementRef, type RefObject } from 'react'
import * as THREE from 'three'
import type { QualityTier } from '../lib/capability'
import { gsap } from '../lib/scroll'
import { buildField, drapeHeight, EARLIER, LATEST, REGIONS, type Extent, type FieldData } from '../terrain/field'
import type { LabelLayer } from '../three/labelLayer'
import { configureRenderer } from '../three/renderer'
import { LabelProjector, type Anchor } from '../three/labels'
import { createOverlayUniforms, SiteOverlays } from '../three/SiteOverlays'
import { createSiteUniforms, disposeSiteUniforms, type SiteUniforms } from '../three/siteUniforms'
import { TerrainMesh } from '../three/TerrainMesh'
import { Trees } from '../three/Trees'
import type { LayerId, LayerState } from './model'

export interface TwinCanvasProps {
  layers: LayerState
  /** Survey position, 0..1. A ref so dragging the timeline does not re-render the scene. */
  survey: RefObject<number>
  labels: LabelLayer
  tier: QualityTier
  active: boolean
  reducedMotion: boolean
  /** Set by the scene so buttons outside the canvas can move the camera. */
  controls: RefObject<TwinControls | null>
}
export interface TwinControls {
  zoom: (factor: number) => void
  reset: () => void
}

const EXTENT: Extent = { minX: -30, maxX: 33, minZ: -20, maxZ: 22 }
const BASE_Y = -7
const INSPECTIONS: ReadonlyArray<readonly [number, number]> = [[19.8, -5], [-14.2, -2], [-3.5, 6.2]]

function createSkirt(field: FieldData, uniforms: SiteUniforms) {
  const { cols, rows, extent, heights } = field
  const edge: Array<[number, number]> = []
  for (let c = 0; c < cols; c++) edge.push([c, rows - 1])
  for (let r = rows - 2; r >= 0; r--) edge.push([cols - 1, r])
  for (let c = cols - 2; c >= 0; c--) edge.push([c, 0])
  for (let r = 1; r < rows; r++) edge.push([0, r])
  const position = new Float32Array(edge.length * 6)
  const top = new Float32Array(edge.length * 4)
  const index: number[] = []
  edge.forEach(([c, r], i) => {
    const x = extent.minX + (c / (cols - 1)) * (extent.maxX - extent.minX)
    const z = extent.minZ + (r / (rows - 1)) * (extent.maxZ - extent.minZ)
    const k = (r * cols + c) * 2
    position.set([x, BASE_Y, z, x, BASE_Y, z], i * 6)
    top.set([BASE_Y, BASE_Y, heights[k], heights[k + 1]], i * 4)
    if (i < edge.length - 1) index.push(i * 2, i * 2 + 2, i * 2 + 1, i * 2 + 1, i * 2 + 2, i * 2 + 3)
  })
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.BufferAttribute(position, 3))
  geometry.setAttribute('aTop', new THREE.BufferAttribute(top, 2))
  geometry.setIndex(index)
  const material = new THREE.ShaderMaterial({
    uniforms: { uMorph: uniforms.uMorph, uNoise: uniforms.uNoise, uSurface: uniforms.uSurface },
    vertexShader: /* glsl */ `
      attribute vec2 aTop;
      uniform float uMorph;
      varying vec3 vP;
      varying float vTop;
      void main() {
        vP = vec3(position.x, mix(aTop.x, aTop.y, uMorph), position.z);
        vTop = step(${(BASE_Y + 0.01).toFixed(2)}, vP.y);
        gl_Position = projectionMatrix * modelViewMatrix * vec4(vP, 1.0);
      }
    `,
    fragmentShader: /* glsl */ `
      uniform sampler2D uNoise;
      uniform float uSurface;
      varying vec3 vP;
      varying float vTop;
      void main() {
        float along = vP.x + vP.z;
        float warp = texture2D(uNoise, vec2(along * 0.012, 0.2)).b * 2.6;
        float band = fract((vP.y + warp) * 0.62);
        float layer = floor((vP.y + warp) * 0.62);
        float grain = texture2D(uNoise, vec2(along * 0.12, vP.y * 0.3)).b;
        vec3 rock = mix(vec3(0.070, 0.042, 0.028), vec3(0.030, 0.034, 0.042), fract(layer * 0.37));
        rock *= 0.7 + 0.7 * grain;
        rock *= 0.75 + 0.25 * smoothstep(0.0, 0.08, band);
        vec3 bare = vec3(0.004, 0.016, 0.028) + vec3(0.0, 0.09, 0.09) * (1.0 - smoothstep(0.0, 0.06, band));
        vec3 color = mix(bare, rock, uSurface) * (0.35 + 0.65 * smoothstep(${BASE_Y.toFixed(1)}, 0.5, vP.y));
        color += vec3(0.0, 0.62, 0.45) * smoothstep(0.985, 1.0, vTop) * 0.7;
        gl_FragColor = vec4(color, 1.0);
        #include <colorspace_fragment>
      }
    `,
    side: THREE.DoubleSide,
  })
  return { geometry, material }
}

function Skirt({ field, uniforms }: { field: FieldData; uniforms: SiteUniforms }) {
  const { geometry, material } = useMemo(() => createSkirt(field, uniforms), [field, uniforms])
  useEffect(() => () => { geometry.dispose(); material.dispose() }, [geometry, material])
  return <mesh geometry={geometry} material={material} />
}

/** Fading survey grid the model stands on. */
function Table() {
  const material = useMemo(
    () =>
      new THREE.ShaderMaterial({
        vertexShader: 'varying vec2 vP; void main() { vP = position.xy; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
        fragmentShader: /* glsl */ `
          varying vec2 vP;
          float grid(float s) { vec2 g = abs(fract(vP / s - 0.5) - 0.5) * s; vec2 l = 1.0 - smoothstep(vec2(0.0), fwidth(vP) * 1.2, g); return max(l.x, l.y); }
          void main() {
            float d = length(vP * vec2(0.8, 1.0));
            float fade = 1.0 - smoothstep(24.0, 72.0, d);
            float a = grid(10.0) * 0.30 + grid(2.5) * 0.08 + 0.10 * (1.0 - smoothstep(10.0, 46.0, d));
            gl_FragColor = vec4(0.03, 0.55, 0.62, a * fade);
            #include <colorspace_fragment>
          }
        `,
        transparent: true,
        depthWrite: false,
      }),
    [],
  )
  useEffect(() => () => material.dispose(), [material])
  return (
    <mesh material={material} rotation-x={-Math.PI / 2} position-y={BASE_Y - 0.05}>
      <planeGeometry args={[160, 160]} />
    </mesh>
  )
}

function InspectionPins({ level }: { level: { value: number } }) {
  const group = useRef<THREE.Group>(null)
  const positions = useMemo(() => INSPECTIONS.map(([x, z]) => new THREE.Vector3(x, drapeHeight(x, z, LATEST), z)), [])
  useFrame(({ clock }) => {
    const root = group.current
    if (!root) return
    root.visible = level.value > 0.01
    root.children.forEach((pin, i) => {
      pin.scale.setScalar(Math.max(0.001, level.value))
      const ring = pin.children[2]
      const k = (clock.elapsedTime * 0.5 + i * 0.33) % 1
      ring.scale.setScalar(0.4 + k * 1.3)
      ;((ring as THREE.Mesh).material as THREE.MeshBasicMaterial).opacity = (1 - k) * 0.9
    })
  })
  return (
    <group ref={group}>
      {positions.map((p, i) => (
        <group key={i} position={p}>
          <mesh position-y={1.2}><cylinderGeometry args={[0.045, 0.045, 2.4, 8]} /><meshBasicMaterial color="#f8fafc" /></mesh>
          <mesh position-y={2.6} rotation-y={Math.PI / 4}><octahedronGeometry args={[0.46, 0]} /><meshBasicMaterial color="#38bdf8" /></mesh>
          <mesh position-y={0.2} rotation-x={-Math.PI / 2}><ringGeometry args={[0.85, 1, 40]} /><meshBasicMaterial color="#38bdf8" transparent depthWrite={false} /></mesh>
        </group>
      ))}
    </group>
  )
}

function CameraControls({ api, reducedMotion }: { api: RefObject<TwinControls | null>; reducedMotion: boolean }) {
  const ref = useRef<ElementRef<typeof OrbitControls>>(null)
  const { camera, gl, size } = useThree()
  const portrait = size.width / size.height < 1.05

  useEffect(() => {
    // Vertical swipes still scroll the page; sideways swipes turn the model.
    gl.domElement.style.touchAction = 'pan-y'
  }, [gl, portrait])

  useEffect(() => {
    const home = portrait ? new THREE.Vector3(34, 58, 86) : new THREE.Vector3(24, 40, 60)
    const target = new THREE.Vector3(portrait ? 2 : 4, -3, 1)
    const fly = (to: THREE.Vector3) => {
      if (reducedMotion) camera.position.copy(to)
      else gsap.to(camera.position, { x: to.x, y: to.y, z: to.z, duration: 0.7, ease: 'power3.out', overwrite: true })
    }
    camera.position.copy(home)
    ref.current?.target.copy(target)
    ref.current?.update()
    api.current = {
      zoom: (factor) => {
        const offset = camera.position.clone().sub(target)
        offset.setLength(THREE.MathUtils.clamp(offset.length() * factor, 24, portrait ? 130 : 105))
        fly(offset.add(target))
      },
      reset: () => fly(home),
    }
    return () => {
      api.current = null
      gsap.killTweensOf(camera.position)
    }
  }, [api, camera, portrait, reducedMotion])

  return (
    <OrbitControls
      ref={ref}
      enableZoom={false}
      enablePan={false}
      enableDamping
      dampingFactor={0.07}
      minPolarAngle={0.35}
      maxPolarAngle={1.32}
      autoRotate={!reducedMotion}
      autoRotateSpeed={0.22}
      onStart={() => {
        if (ref.current) ref.current.autoRotate = false
      }}
    />
  )
}

function Scene({ layers, survey, labels, tier, reducedMotion, controls }: Omit<TwinCanvasProps, 'active'>) {
  const high = tier === 'high'
  const uniforms = useMemo(() => {
    const u = createSiteUniforms()
    u.uFog.value.set(400, 500)
    u.uFade.value.set(400, 500)
    return u
  }, [])
  const field = useMemo(() => buildField(EXTENT, high ? 230 : 160, high ? 154 : 107, EARLIER, LATEST), [high])
  const overlays = useMemo(() => {
    const o = createOverlayUniforms(1)
    return o
  }, [])
  const levels = useMemo<Record<LayerId, { value: number }>>(
    () => ({ terrain: { value: 1 }, lease: { value: 1 }, detections: { value: 1 }, sand: { value: 1 }, markers: { value: 1 } }),
    [],
  )
  const anchors = useMemo<Record<string, Anchor>>(() => {
    const at = (x: number, z: number, lift: number) => new THREE.Vector3(x, Math.max(0, drapeHeight(x, z, LATEST)) + lift, z)
    return {
      excursion: { position: at(REGIONS.excursion.cx, REGIONS.excursion.cz, 3), opacity: () => levels.detections.value },
      westPit: { position: at(REGIONS.westPit.cx, REGIONS.westPit.cz, 3), opacity: () => levels.detections.value * THREE.MathUtils.smoothstep(uniforms.uMorph.value, 0.3, 0.7) },
      sand: { position: at(REGIONS.sandEast.cx, REGIONS.sandEast.cz, 1.4), opacity: () => levels.sand.value },
      lease: { position: at(-6.5, -16.5, 1.6), opacity: () => levels.lease.value },
      marker: { position: at(INSPECTIONS[2][0], INSPECTIONS[2][1], 3.3), opacity: () => levels.markers.value },
    }
  }, [levels, uniforms])

  useEffect(() => () => disposeSiteUniforms(uniforms), [uniforms])
  useEffect(() => {
    const ids = Object.keys(levels) as LayerId[]
    const tweens = ids.map((id) => gsap.to(levels[id], { value: layers[id] ? 1 : 0, duration: reducedMotion ? 0 : 0.7, ease: 'power2.inOut' }))
    return () => tweens.forEach((t) => t.kill())
  }, [layers, levels, reducedMotion])

  useFrame((_, delta) => {
    uniforms.uTime.value += reducedMotion ? 0 : Math.min(delta, 0.1)
    const goal = survey.current
    const ease = reducedMotion ? 1 : 1 - Math.exp(-delta * 9)
    uniforms.uMorph.value += (goal - uniforms.uMorph.value) * ease
    const m = uniforms.uMorph.value
    uniforms.uSurface.value = levels.terrain.value
    uniforms.uGrid.value = 0.35 + (1 - levels.terrain.value) * 0.5
    uniforms.uContour.value = 0.35 + (1 - levels.terrain.value) * 1.1
    uniforms.uDetect.value = levels.detections.value
    uniforms.uDetectSand.value = levels.sand.value
    const appear = THREE.MathUtils.smoothstep(m, 0.15, 0.5)
    for (const [u, level, k] of [
      [overlays.mainPit, levels.detections, 1], [overlays.excursion, levels.detections, 1], [overlays.westPit, levels.detections, appear],
      [overlays.sandWest, levels.sand, 1], [overlays.sandEast, levels.sand, 1], [overlays.lease, levels.lease, 1],
    ] as const) {
      u.draw.value = 0.001 + level.value
      u.opacity.value = Math.min(1, level.value * 1.5) * k
    }
  }, -1)

  return (
    <>
      <Table />
      <TerrainMesh field={field} uniforms={uniforms} />
      <Skirt field={field} uniforms={uniforms} />
      <Trees count={high ? 1500 : 600} detail={high ? 1 : 0} extent={{ minX: -29.5, maxX: 32.5, minZ: -19.5, maxZ: 21.5 }} stateA={EARLIER} stateB={LATEST} uniforms={uniforms} />
      <SiteOverlays uniforms={uniforms} overlays={overlays} stateA={EARLIER} stateB={LATEST} />
      <InspectionPins level={levels.markers} />
      <CameraControls api={controls} reducedMotion={reducedMotion} />
      <LabelProjector layer={labels} anchors={anchors} />
    </>
  )
}

export default function TwinCanvas({ active, ...scene }: TwinCanvasProps) {
  return (
    <Canvas
      frameloop={active ? 'always' : 'never'}
      dpr={[1, scene.tier === 'high' ? 1.6 : 1.4]}
      camera={{ fov: 36, near: 1, far: 260, position: [20, 27, 42] }}
      gl={{ antialias: true, alpha: true }}
      onCreated={({ gl }) => configureRenderer(gl)}
      aria-hidden
    >
      <Scene {...scene} />
    </Canvas>
  )
}
