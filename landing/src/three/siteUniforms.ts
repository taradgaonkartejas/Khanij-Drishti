import * as THREE from 'three'
import { SUN } from '../terrain/field'
import { createNoiseTexture } from './noiseTexture'

/**
 * One uniform set is shared by every material that draws the site, so a scene
 * writes each value once per frame and React never re-renders to animate.
 */
export function createSiteUniforms() {
  return {
    uTime: { value: 0 },
    /** 1 = states are split by the scan line, 0 = blended by uMorph */
    uUseScan: { value: 0 },
    uScanX: { value: -60 },
    uScanGlow: { value: 0 },
    uSwath: { value: new THREE.Vector3(4.6, 14, 0) },
    uMorph: { value: 0 },
    uSurface: { value: 1 },
    uGrid: { value: 0 },
    uContour: { value: 0 },
    uDetect: { value: 0 },
    uDetectSand: { value: 0 },
    uDim: { value: 1 },
    uFog: { value: new THREE.Vector2(60, 130) },
    uFade: { value: new THREE.Vector2(34, 52) },
    uBackground: { value: new THREE.Color('#07111F') },
    uSun: { value: new THREE.Vector3(...SUN).normalize() },
    uNoise: { value: createNoiseTexture() },
  }
}

export type SiteUniforms = ReturnType<typeof createSiteUniforms>

export function disposeSiteUniforms(uniforms: SiteUniforms): void {
  uniforms.uNoise.value.dispose()
}

export const REVEAL_GLSL = /* glsl */ `
  uniform float uUseScan;
  uniform float uScanX;
  uniform float uMorph;
  float siteReveal(float x) {
    return mix(uMorph, 1.0 - smoothstep(uScanX - 1.4, uScanX + 0.4, x), uUseScan);
  }
`
