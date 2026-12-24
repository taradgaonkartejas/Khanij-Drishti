import { useEffect, useMemo } from 'react'
import * as THREE from 'three'
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js'

const placed = (g: THREE.BufferGeometry, x: number, y: number, z: number, rx = 0, rz = 0) => {
  const out = g.index ? g.toNonIndexed() : g
  if (out !== g) g.dispose()
  return out.applyMatrix4(new THREE.Matrix4().makeRotationFromEuler(new THREE.Euler(rx, 0, rz)).setPosition(x, y, z))
}

function merge(parts: THREE.BufferGeometry[]): THREE.BufferGeometry {
  const merged = mergeGeometries(parts)
  parts.forEach((p) => p.dispose())
  return merged
}

function createCellTexture(): THREE.CanvasTexture {
  const canvas = document.createElement('canvas')
  canvas.width = 256
  canvas.height = 128
  const ctx = canvas.getContext('2d')!
  ctx.fillStyle = '#9fb4cc'
  ctx.fillRect(0, 0, 256, 128)
  for (let y = 0; y < 4; y++) {
    for (let x = 0; x < 8; x++) {
      const g = ctx.createLinearGradient(x * 32, y * 32, x * 32 + 32, y * 32 + 32)
      g.addColorStop(0, '#12305e')
      g.addColorStop(1, (x + y) % 2 ? '#0a1c3d' : '#0d2550')
      ctx.fillStyle = g
      ctx.fillRect(x * 32 + 1, y * 32 + 1, 30, 30)
    }
  }
  const texture = new THREE.CanvasTexture(canvas)
  texture.colorSpace = THREE.SRGBColorSpace
  texture.anisotropy = 4
  return texture
}

/** Earth-observation satellite, about 7 units across, sensor facing -Y. */
export function Satellite() {
  const parts = useMemo(() => {
    const box = (w: number, h: number, d: number) => new THREE.BoxGeometry(w, h, d)
    const wings: THREE.BufferGeometry[] = []
    const metal: THREE.BufferGeometry[] = [
      placed(new THREE.CylinderGeometry(0.42, 0.5, 0.5, 28, 1), 0, -0.98, 0),
      placed(new THREE.CylinderGeometry(0.05, 0.05, 0.8, 8), 0.2, 1.05, 0.25),
      placed(new THREE.SphereGeometry(0.62, 28, 10, 0, Math.PI * 2, 0, 0.95), 0.2, 0.95, 0.25, Math.PI),
      placed(new THREE.CylinderGeometry(0.03, 0.03, 0.9, 6), -0.35, 1.1, -0.35),
    ]
    for (const side of [-1, 1]) {
      metal.push(placed(new THREE.CylinderGeometry(0.05, 0.05, 0.7, 8), 0, 0.1, side * 0.95, Math.PI / 2))
      for (let i = 0; i < 2; i++) {
        const z = side * (1.95 + i * 1.32)
        wings.push(placed(box(1.35, 0.03, 1.24), 0, 0.1, z))
        metal.push(placed(box(1.43, 0.05, 0.04), 0, 0.1, z - 0.64), placed(box(1.43, 0.05, 0.04), 0, 0.1, z + 0.64))
      }
    }
    return {
      foil: merge([placed(box(1.05, 1.3, 1.15), 0, 0.02, 0), placed(box(0.5, 0.34, 0.5), -0.5, -0.45, 0.2)]),
      metal: merge(metal),
      wings: merge(wings),
      lens: new THREE.CircleGeometry(0.36, 28).rotateX(Math.PI / 2).translate(0, -1.235, 0),
    }
  }, [])
  const materials = useMemo(
    () => ({
      foil: new THREE.MeshStandardMaterial({ color: '#e8b35e', metalness: 0.62, roughness: 0.38, emissive: '#5a3508', emissiveIntensity: 0.55 }),
      metal: new THREE.MeshStandardMaterial({ color: '#cfd8e3', metalness: 0.7, roughness: 0.35, side: THREE.DoubleSide }),
      wings: new THREE.MeshStandardMaterial({ map: createCellTexture(), metalness: 0.55, roughness: 0.28, emissive: '#0b2a55', emissiveIntensity: 0.35 }),
      lens: new THREE.MeshBasicMaterial({ color: '#7dffe6', toneMapped: false }),
    }),
    [],
  )
  useEffect(() => () => Object.values(parts).forEach((g) => g.dispose()), [parts])
  useEffect(
    () => () => {
      materials.wings.map?.dispose()
      Object.values(materials).forEach((m) => m.dispose())
    },
    [materials],
  )
  return (
    <group>
      <mesh geometry={parts.foil} material={materials.foil} />
      <mesh geometry={parts.metal} material={materials.metal} />
      <mesh geometry={parts.wings} material={materials.wings} />
      <mesh geometry={parts.lens} material={materials.lens} />
    </group>
  )
}
