import { useEffect, useMemo } from 'react'
import * as THREE from 'three'

/** Night-sky gradient behind the terrain, so ridgelines have something to cut into. */
export function Backdrop({ horizon = 0.72, strength = 1 }: { horizon?: number; strength?: number }) {
  const material = useMemo(
    () =>
      new THREE.ShaderMaterial({
        uniforms: { uHorizon: { value: horizon }, uStrength: { value: strength } },
        vertexShader: 'varying vec2 vUv; void main() { vUv = position.xy * 0.5 + 0.5; gl_Position = vec4(position.xy, 1.0, 1.0); }',
        fragmentShader: /* glsl */ `
          uniform float uHorizon, uStrength;
          varying vec2 vUv;
          void main() {
            float d = vUv.y - uHorizon;
            float glow = exp(-abs(d) * (d > 0.0 ? 5.5 : 9.0)) * (0.45 + 0.55 * exp(-pow((vUv.x - 0.32) * 2.2, 2.0)));
            vec3 color = vec3(0.0021, 0.0056, 0.0137) + vec3(0.018, 0.085, 0.125) * glow * uStrength;
            gl_FragColor = vec4(color, 1.0);
            #include <colorspace_fragment>
          }
        `,
        depthTest: false,
        depthWrite: false,
      }),
    [horizon, strength],
  )
  useEffect(() => () => material.dispose(), [material])
  return (
    <mesh material={material} frustumCulled={false} renderOrder={-10}>
      <planeGeometry args={[2, 2]} />
    </mesh>
  )
}
