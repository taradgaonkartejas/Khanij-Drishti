import { useEffect, useMemo } from 'react'
import * as THREE from 'three'
import { drapeHeight, type SiteState } from '../terrain/field'
import { REVEAL_GLSL, type SiteUniforms } from './siteUniforms'

type Path = ReadonlyArray<readonly [number, number]>

interface Props {
  /** Closed outline in state A and B; both need the same point count. */
  pathA: Path
  pathB: Path
  stateA: SiteState
  stateB: SiteState
  uniforms: SiteUniforms
  /** 0..1 fraction of the outline that is drawn. */
  draw: THREE.IUniform<number>
  opacity: THREE.IUniform<number>
  color: string
  width?: number
  dash?: number
  /** Draws a translucent upright wall instead of a flat ribbon. */
  wall?: number
}

const vertexShader = /* glsl */ `
  attribute vec3 aB;
  attribute vec2 aUv;
  ${REVEAL_GLSL}
  varying vec2 vUv;
  void main() {
    vUv = aUv;
    vec3 p = mix(position, aB, siteReveal(position.x));
    gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0);
  }
`

const fragmentShader = /* glsl */ `
  uniform vec3 uColor;
  uniform float uTime, uDraw, uOpacity, uDash, uLength, uWall;
  varying vec2 vUv;
  void main() {
    if (vUv.x > uDraw) discard;
    float alpha;
    if (uWall > 0.5) {
      alpha = (1.0 - vUv.y) * (1.0 - vUv.y) * 0.34 + smoothstep(0.93, 0.98, vUv.y) * 0.35;
      alpha *= 0.85 + 0.15 * sin(vUv.x * uLength * 3.0 - uTime * 1.5);
    } else {
      float v = abs(vUv.y * 2.0 - 1.0);
      float core = 1.0 - smoothstep(0.14, 0.26, v);
      if (uDash > 0.0) core *= smoothstep(0.42, 0.5, abs(fract(vUv.x * uLength / uDash - uTime * 0.25) - 0.5) + 0.22);
      alpha = core + exp(-v * v * 7.0) * 0.32 * (1.0 - v);
    }
    float head = exp(-abs(vUv.x - uDraw) * 60.0) * step(uDraw, 0.995);
    gl_FragColor = vec4(uColor * (1.0 + head * 1.5), min(1.0, alpha + head * 0.4 * alpha) * uOpacity);
    #include <colorspace_fragment>
  }
`

function samplePath(path: Path, state: SiteState, half: number, wall: number) {
  const n = path.length
  const out = new Float32Array((n + 1) * 6)
  let length = 0
  for (let i = 0; i <= n; i++) {
    const [x, z] = path[i % n]
    const [px, pz] = path[(i - 1 + n) % n]
    const [nx, nz] = path[(i + 1) % n]
    const tx = nx - px
    const tz = nz - pz
    const len = Math.hypot(tx, tz) || 1
    if (i > 0) length += Math.hypot(x - px, z - pz)
    const ox = wall ? 0 : (-tz / len) * half
    const oz = wall ? 0 : (tx / len) * half
    const y0 = drapeHeight(x - ox, z - oz, state)
    const y1 = drapeHeight(x + ox, z + oz, state)
    const y = Math.max(y0, y1, drapeHeight(x, z, state)) + (wall ? -0.1 : 0.16)
    out.set([x - ox, y, z - oz, x + ox, wall ? y + wall : y, z + oz], i * 6)
  }
  return { positions: out, length }
}

/** An outline draped over the terrain that can draw itself on and morph between surveys. */
export function DrapedLine({ pathA, pathB, stateA, stateB, uniforms, draw, opacity, color, width = 0.8, dash = 0, wall = 0 }: Props) {
  const { geometry, length } = useMemo(() => {
    const a = samplePath(pathA, stateA, width / 2, wall)
    const b = samplePath(pathB, stateB, width / 2, wall)
    const count = pathA.length + 1
    const uv = new Float32Array(count * 4)
    const index: number[] = []
    for (let i = 0; i < count; i++) {
      uv.set([i / (count - 1), 0, i / (count - 1), 1], i * 4)
      if (i < count - 1) index.push(i * 2, i * 2 + 1, i * 2 + 2, i * 2 + 2, i * 2 + 1, i * 2 + 3)
    }
    const g = new THREE.BufferGeometry()
    g.setAttribute('position', new THREE.BufferAttribute(a.positions, 3))
    g.setAttribute('aB', new THREE.BufferAttribute(b.positions, 3))
    g.setAttribute('aUv', new THREE.BufferAttribute(uv, 2))
    g.setIndex(index)
    return { geometry: g, length: b.length }
  }, [pathA, pathB, stateA, stateB, width, wall])

  const material = useMemo(
    () =>
      new THREE.ShaderMaterial({
        uniforms: {
          uTime: uniforms.uTime,
          uUseScan: uniforms.uUseScan,
          uScanX: uniforms.uScanX,
          uMorph: uniforms.uMorph,
          uDraw: draw,
          uOpacity: opacity,
          uColor: { value: new THREE.Color(color) },
          uDash: { value: dash },
          uLength: { value: length },
          uWall: { value: wall ? 1 : 0 },
        },
        vertexShader,
        fragmentShader,
        transparent: true,
        depthWrite: false,
        side: THREE.DoubleSide,
        polygonOffset: true,
        polygonOffsetFactor: -4,
        polygonOffsetUnits: -4,
      }),
    [uniforms, draw, opacity, color, dash, length, wall],
  )
  useEffect(() => () => geometry.dispose(), [geometry])
  useEffect(() => () => material.dispose(), [material])
  return <mesh geometry={geometry} material={material} frustumCulled={false} renderOrder={wall ? 3 : 2} />
}

/** Evenly spaced points along a closed polygon. */
export function densify(corners: Path, spacing = 0.5): Array<[number, number]> {
  const out: Array<[number, number]> = []
  corners.forEach(([ax, az], i) => {
    const [bx, bz] = corners[(i + 1) % corners.length]
    const steps = Math.max(1, Math.round(Math.hypot(bx - ax, bz - az) / spacing))
    for (let s = 0; s < steps; s++) out.push([ax + ((bx - ax) * s) / steps, az + ((bz - az) * s) / steps])
  })
  return out
}
