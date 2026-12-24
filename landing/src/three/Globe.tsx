import { useLoader } from '@react-three/fiber'
import { useEffect, useMemo } from 'react'
import * as THREE from 'three'

export const GLOBE_RADIUS = 10
export const SITE_LAT = 19.95
export const SITE_LON = 79.3

export function latLonToVector(lat: number, lon: number, radius = GLOBE_RADIUS): THREE.Vector3 {
  const phi = THREE.MathUtils.degToRad(90 - lat)
  const theta = THREE.MathUtils.degToRad(lon + 180)
  return new THREE.Vector3(-Math.sin(phi) * Math.cos(theta), Math.cos(phi), Math.sin(phi) * Math.sin(theta)).multiplyScalar(radius)
}

const earthVertex = /* glsl */ `
  varying vec2 vUv;
  varying vec3 vN;
  varying vec3 vView;
  void main() {
    vUv = uv;
    vN = normalize(mat3(modelMatrix) * normal);
    vec4 world = modelMatrix * vec4(position, 1.0);
    vView = normalize(cameraPosition - world.xyz);
    gl_Position = projectionMatrix * viewMatrix * world;
  }
`
const earthFragment = /* glsl */ `
  uniform sampler2D uDay, uNight;
  uniform vec3 uSunDir;
  varying vec2 vUv;
  varying vec3 vN;
  varying vec3 vView;
  void main() {
    vec3 day = texture2D(uDay, vUv).rgb;
    float night = texture2D(uNight, vUv).r;
    float ocean = smoothstep(0.02, 0.10, day.b - day.r * 0.9);
    // Grade the photo into the page palette while keeping land recognisable.
    vec3 land = pow(day, vec3(0.92)) * vec3(1.30, 1.22, 1.05);
    vec3 sea = vec3(0.006, 0.030, 0.062) + day * vec3(0.10, 0.34, 0.50);
    vec3 surface = mix(land, sea, ocean);
    float ndl = dot(vN, uSunDir);
    float lit = smoothstep(-0.12, 0.75, ndl);
    vec3 color = surface * (lit * 1.55 + 0.025);
    color += vec3(1.0, 0.66, 0.32) * pow(night, 1.7) * 1.5 * (1.0 - smoothstep(-0.05, 0.30, ndl));
    float spec = pow(max(dot(reflect(-uSunDir, vN), vView), 0.0), 26.0) * ocean;
    color += spec * vec3(0.30, 0.42, 0.45);

    vec2 deg = vec2(vUv.x * 360.0, vUv.y * 180.0);
    vec2 g = abs(fract(deg / 15.0 - 0.5) - 0.5) * 15.0;
    vec2 l = 1.0 - smoothstep(vec2(0.0), fwidth(deg) * 1.1, g);
    color += vec3(0.0, 0.45, 0.42) * max(l.x, l.y) * 0.13;

    float rim = pow(1.0 - max(dot(vN, vView), 0.0), 3.2);
    color += vec3(0.05, 0.42, 0.75) * rim * (0.20 + 0.95 * lit);
    gl_FragColor = vec4(color, 1.0);
    #include <colorspace_fragment>
  }
`
const airFragment = /* glsl */ `
  uniform vec3 uSunDir;
  varying vec3 vN;
  varying vec3 vView;
  void main() {
    float edge = max(dot(-vN, vView), 0.0);
    float glow = pow(edge * 2.1, 3.2);
    float lit = smoothstep(-0.55, 0.8, dot(vN, uSunDir));
    gl_FragColor = vec4(vec3(0.05, 0.50, 0.85), min(1.0, glow) * (0.08 + 0.85 * lit));
    #include <colorspace_fragment>
  }
`

export function Globe({ highDetail }: { highDetail: boolean }) {
  const [day, night] = useLoader(THREE.TextureLoader, [highDetail ? '/earth-day.webp' : '/earth-day-sm.webp', '/earth-night.webp'])
  const { sphere, air, earthMaterial, airMaterial } = useMemo(() => {
    day.colorSpace = THREE.SRGBColorSpace
    day.anisotropy = 8
    const uSunDir = { value: new THREE.Vector3(-0.55, 0.42, 0.72).normalize() }
    return {
      sphere: new THREE.SphereGeometry(GLOBE_RADIUS, 96, 64),
      air: new THREE.SphereGeometry(GLOBE_RADIUS * 1.12, 64, 48),
      earthMaterial: new THREE.ShaderMaterial({
        uniforms: { uDay: { value: day }, uNight: { value: night }, uSunDir },
        vertexShader: earthVertex,
        fragmentShader: earthFragment,
      }),
      airMaterial: new THREE.ShaderMaterial({
        uniforms: { uSunDir },
        vertexShader: earthVertex,
        fragmentShader: airFragment,
        side: THREE.BackSide,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
      }),
    }
  }, [day, night])
  useEffect(
    () => () => {
      sphere.dispose()
      air.dispose()
      earthMaterial.dispose()
      airMaterial.dispose()
      day.dispose()
      night.dispose()
      useLoader.clear(THREE.TextureLoader, ['/earth-day.webp', '/earth-day-sm.webp', '/earth-night.webp'])
    },
    [sphere, air, earthMaterial, airMaterial, day, night],
  )
  return (
    <>
      <mesh geometry={sphere} material={earthMaterial} />
      <mesh geometry={air} material={airMaterial} />
    </>
  )
}
