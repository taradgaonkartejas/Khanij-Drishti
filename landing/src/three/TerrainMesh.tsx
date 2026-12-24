import { useEffect, useMemo } from 'react'
import * as THREE from 'three'
import type { FieldData } from '../terrain/field'
import type { SiteUniforms } from './siteUniforms'
import { createTerrainMaterial } from './terrainMaterial'

function createTerrainGeometry(field: FieldData): THREE.BufferGeometry {
  const { cols, rows, extent } = field
  const positions = new Float32Array(cols * rows * 3)
  const indices = new Uint32Array((cols - 1) * (rows - 1) * 6)
  for (let r = 0, i = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++, i += 3) {
      positions[i] = extent.minX + (c / (cols - 1)) * (extent.maxX - extent.minX)
      positions[i + 2] = extent.minZ + (r / (rows - 1)) * (extent.maxZ - extent.minZ)
    }
  }
  for (let r = 0, i = 0; r < rows - 1; r++) {
    for (let c = 0; c < cols - 1; c++) {
      const a = r * cols + c
      const b = a + cols
      indices.set([a, b, a + 1, a + 1, b, b + 1], i)
      i += 6
    }
  }
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3))
  geometry.setAttribute('aHeight', new THREE.BufferAttribute(field.heights, 2))
  geometry.setAttribute('aNormal', new THREE.BufferAttribute(field.normals, 4))
  geometry.setAttribute('aLight', new THREE.BufferAttribute(field.light, 2))
  geometry.setAttribute('aMaskA', new THREE.BufferAttribute(field.masksA, 4))
  geometry.setAttribute('aMaskB', new THREE.BufferAttribute(field.masksB, 4))
  geometry.setIndex(new THREE.BufferAttribute(indices, 1))
  return geometry
}

export function TerrainMesh({ field, uniforms }: { field: FieldData; uniforms: SiteUniforms }) {
  const geometry = useMemo(() => createTerrainGeometry(field), [field])
  const material = useMemo(() => createTerrainMaterial(uniforms), [uniforms])
  useEffect(() => () => geometry.dispose(), [geometry])
  useEffect(() => () => material.dispose(), [material])
  return <mesh geometry={geometry} material={material} frustumCulled={false} />
}
