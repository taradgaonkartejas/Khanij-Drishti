import { useEffect, useMemo } from 'react'
import * as THREE from 'three'
import { noise, sampleSite, type Extent, type SiteState } from '../terrain/field'
import { REVEAL_GLSL, type SiteUniforms } from './siteUniforms'

interface Props {
  count: number
  /** Subdivision of each canopy. */
  detail: 0 | 1
  extent: Extent
  stateA: SiteState
  stateB: SiteState
  uniforms: SiteUniforms
}

const vertexShader = /* glsl */ `
  attribute vec4 aPlace;
  attribute vec2 aKeep;
  uniform float uSurface;
  ${REVEAL_GLSL}
  varying vec3 vN;
  varying float vTone;
  varying float vDepth;
  varying vec2 vXZ;
  void main() {
    float keep = mix(aKeep.x, aKeep.y, siteReveal(aPlace.x)) * uSurface;
    vN = normalize(normal);
    vTone = fract(aPlace.x * 13.7 + aPlace.z * 7.1);
    vec3 p = position * aPlace.w * keep * vec3(1.0, 1.15, 1.0) + aPlace.xyz;
    vXZ = p.xz;
    vec4 mv = modelViewMatrix * vec4(p, 1.0);
    vDepth = -mv.z;
    gl_Position = projectionMatrix * mv;
  }
`
const fragmentShader = /* glsl */ `
  uniform vec3 uSun, uBackground;
  uniform vec2 uFog, uFade;
  uniform float uDim;
  varying vec3 vN;
  varying float vTone;
  varying float vDepth;
  varying vec2 vXZ;
  void main() {
    vec3 base = mix(vec3(0.014, 0.040, 0.020), vec3(0.045, 0.075, 0.026), vTone);
    float sun = max(dot(normalize(vN), uSun), 0.0);
    vec3 color = base * (vec3(2.9, 2.35, 1.75) * sun + vec3(0.30, 0.44, 0.62) * (0.4 + 0.5 * vN.y)) * (0.55 + 0.6 * smoothstep(-0.6, 0.9, vN.y)) * uDim;
    color = mix(color, uBackground, smoothstep(uFog.x, uFog.y, vDepth) * 0.92);
    color = mix(uBackground, color, 1.0 - smoothstep(uFade.x, uFade.y, length(vXZ * vec2(1.0, 1.42))));
    gl_FragColor = vec4(color, 1.0);
    #include <colorspace_fragment>
  }
`

export function Trees({ count, detail, extent, stateA, stateB, uniforms }: Props) {
  const geometry = useMemo(() => {
    const place: number[] = []
    const keep: number[] = []
    // Fixed seed, so the forest is identical on every visit.
    let seed = 1234567
    const random = () => {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
      return seed / 4294967296
    }
    for (let tries = 0; place.length < count * 4 && tries < count * 12; tries++) {
      const x = extent.minX + random() * (extent.maxX - extent.minX)
      const z = extent.minZ + random() * (extent.maxZ - extent.minZ)
      if (noise(x * 0.13 + 40, z * 0.13) + noise(x * 0.4, z * 0.4 + 9) * 0.5 < 0.72) continue
      const a = sampleSite(x, z, stateA)
      if (a.river < 0.9) continue
      const b = sampleSite(x, z, stateB)
      const clear = (s: typeof a) => (s.pit > 0.5 && s.works > 0.4 && s.sand > 0.2 ? 1 : 0)
      if (!clear(a) && !clear(b)) continue
      place.push(x, a.height + 0.12, z, 0.13 + random() * 0.19)
      keep.push(clear(a), clear(b))
    }
    const source = new THREE.IcosahedronGeometry(1, detail)
    const canopy = source.getAttribute('position')
    // Uneven canopies with outward normals, so crowns do not read as facets.
    for (let i = 0; i < canopy.count; i++) {
      const [px, py, pz] = [canopy.getX(i), canopy.getY(i), canopy.getZ(i)]
      const bump = 0.82 + 0.36 * noise(px * 2.3 + 9, pz * 2.3 + py * 1.9 + 9)
      canopy.setXYZ(i, px * bump, py * bump, pz * bump)
    }
    const g = new THREE.InstancedBufferGeometry()
    g.setAttribute('position', source.getAttribute('position').clone())
    g.setAttribute('normal', new THREE.IcosahedronGeometry(1, detail).getAttribute('position').clone())
    g.setAttribute('aPlace', new THREE.InstancedBufferAttribute(new Float32Array(place), 4))
    g.setAttribute('aKeep', new THREE.InstancedBufferAttribute(new Float32Array(keep), 2))
    g.instanceCount = keep.length / 2
    source.dispose()
    return g
  }, [count, detail, extent, stateA, stateB])
  const material = useMemo(
    () => new THREE.ShaderMaterial({ uniforms: uniforms as unknown as Record<string, THREE.IUniform>, vertexShader, fragmentShader }),
    [uniforms],
  )
  useEffect(() => () => geometry.dispose(), [geometry])
  useEffect(() => () => material.dispose(), [material])
  return <mesh geometry={geometry} material={material} frustumCulled={false} />
}
