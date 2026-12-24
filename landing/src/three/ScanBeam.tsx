import { useEffect, useMemo } from 'react'
import * as THREE from 'three'

interface Props {
  /** Half-size of the footprint at y = -1. Scale the parent to set length. */
  halfX: number
  halfZ: number
  intensity: THREE.IUniform<number>
  time: THREE.IUniform<number>
  color?: string
}

const vertexShader = /* glsl */ `
  attribute vec2 aUv;
  varying vec2 vUv;
  void main() {
    vUv = aUv;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`
const fragmentShader = /* glsl */ `
  uniform vec3 uColor;
  uniform float uIntensity, uTime;
  varying vec2 vUv;
  void main() {
    float along = vUv.y;
    float across = abs(vUv.x * 2.0 - 1.0);
    float falloff = 0.20 * pow(1.0 - along, 1.8) + 0.022;
    float pulse = smoothstep(0.90, 1.0, sin(along * 26.0 - uTime * 5.0)) * 0.10 * (1.0 - along * 0.6);
    float rib = smoothstep(0.90, 1.0, across) * 0.13;
    gl_FragColor = vec4(uColor, (falloff + pulse + rib) * uIntensity);
    #include <colorspace_fragment>
  }
`

/** Pyramid of light from the sensor to its footprint on the ground. */
export function ScanBeam({ halfX, halfZ, intensity, time, color = '#2ff5d6' }: Props) {
  const geometry = useMemo(() => {
    const corners = [[-halfX, -halfZ], [halfX, -halfZ], [halfX, halfZ], [-halfX, halfZ]]
    const position: number[] = []
    const uv: number[] = []
    // Subdivide each face lengthwise so the gradient interpolates cleanly to the apex.
    const rows = 10
    corners.forEach(([ax, az], i) => {
      const [bx, bz] = corners[(i + 1) % 4]
      for (let r = 0; r < rows; r++) {
        const t0 = r / rows
        const t1 = (r + 1) / rows
        position.push(
          ax * t0, -t0, az * t0, ax * t1, -t1, az * t1, bx * t1, -t1, bz * t1,
          ax * t0, -t0, az * t0, bx * t1, -t1, bz * t1, bx * t0, -t0, bz * t0,
        )
        uv.push(0, t0, 0, t1, 1, t1, 0, t0, 1, t1, 1, t0)
      }
    })
    const g = new THREE.BufferGeometry()
    g.setAttribute('position', new THREE.Float32BufferAttribute(position, 3))
    g.setAttribute('aUv', new THREE.Float32BufferAttribute(uv, 2))
    return g
  }, [halfX, halfZ])
  const material = useMemo(
    () =>
      new THREE.ShaderMaterial({
        uniforms: { uColor: { value: new THREE.Color(color) }, uIntensity: intensity, uTime: time },
        vertexShader,
        fragmentShader,
        transparent: true,
        depthWrite: false,
        side: THREE.DoubleSide,
        blending: THREE.AdditiveBlending,
      }),
    [color, intensity, time],
  )
  useEffect(() => () => geometry.dispose(), [geometry])
  useEffect(() => () => material.dispose(), [material])
  return <mesh geometry={geometry} material={material} frustumCulled={false} renderOrder={5} />
}
