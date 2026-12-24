import { useFrame } from '@react-three/fiber'
import { useEffect, useMemo, useRef } from 'react'
import * as THREE from 'three'
import type { Rig } from './rig'

/** Full-screen cloud layer the camera drops through between orbit and ground. */
export function CloudVeil({ rig, noise, time }: { rig: Rig; noise: THREE.IUniform<THREE.Texture>; time: THREE.IUniform<number> }) {
  const mesh = useRef<THREE.Mesh>(null)
  const material = useMemo(
    () =>
      new THREE.ShaderMaterial({
        uniforms: { uVeil: { value: 0 }, uAspect: { value: 1 }, uTravel: { value: 0 }, uTime: time, uNoise: noise },
        vertexShader: /* glsl */ `
          varying vec2 vUv;
          void main() { vUv = position.xy; gl_Position = vec4(position.xy, 0.0, 1.0); }
        `,
        fragmentShader: /* glsl */ `
          uniform float uVeil, uAspect, uTravel, uTime;
          uniform sampler2D uNoise;
          varying vec2 vUv;
          float cloud(vec2 p) {
            return texture2D(uNoise, p).b * 0.62 + texture2D(uNoise, p * 2.7 + 0.3).b * 0.38;
          }
          void main() {
            vec2 p = vUv * vec2(uAspect, 1.0);
            // Two layers scaling at different rates read as falling through depth.
            float a = cloud(p * (0.17 - uTravel * 0.10) + vec2(uTime * 0.002, 0.1));
            float b = cloud(p * (0.34 - uTravel * 0.24) + vec2(0.4, uTime * 0.003));
            float d = a * 0.55 + b * 0.45;
            float cover = smoothstep(1.02 - uVeil * 1.05, 1.32 - uVeil * 1.05, d + 0.28);
            cover = max(cover, smoothstep(0.82, 1.0, uVeil));
            vec3 color = mix(vec3(0.030, 0.085, 0.130), vec3(0.30, 0.42, 0.50), smoothstep(0.35, 0.75, d));
            gl_FragColor = vec4(color, cover * smoothstep(0.0, 0.12, uVeil));
            #include <colorspace_fragment>
          }
        `,
        transparent: true,
        depthTest: false,
        depthWrite: false,
      }),
    [noise, time],
  )
  useEffect(() => () => material.dispose(), [material])
  useFrame(({ size }) => {
    if (!mesh.current) return
    mesh.current.visible = rig.veil > 0.002
    material.uniforms.uVeil.value = rig.veil
    material.uniforms.uTravel.value = rig.ground < 0.5 ? rig.veil * 0.5 : 1 - rig.veil * 0.5
    material.uniforms.uAspect.value = size.width / size.height
  })
  return (
    <mesh ref={mesh} material={material} frustumCulled={false} renderOrder={50}>
      <planeGeometry args={[2, 2]} />
    </mesh>
  )
}
