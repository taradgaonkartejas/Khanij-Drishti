import { useFrame } from '@react-three/fiber'
import { useEffect, useMemo, useRef } from 'react'
import * as THREE from 'three'
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js'
import { drapeHeight, LATEST } from '../terrain/field'

const ROUTE: Array<[number, number]> = [[-6, 4.6], [3, 4.4], [11, 3.6], [17.5, 0], [27, -2.4], [38, -1]]
const COUNT = 5

/** Haul trucks on the site road, visible once the scan line has passed them. */
export function Vehicles({ visibleUpTo }: { visibleUpTo: () => number }) {
  const ref = useRef<THREE.InstancedMesh>(null)
  const curve = useMemo(
    () => new THREE.CatmullRomCurve3(ROUTE.map(([x, z]) => new THREE.Vector3(x, drapeHeight(x, z, LATEST) + 0.22, z))),
    [],
  )
  const geometry = useMemo(() => {
    const bed = new THREE.BoxGeometry(0.34, 0.26, 0.6).translate(0, 0.05, -0.1)
    const cab = new THREE.BoxGeometry(0.3, 0.2, 0.2).translate(0, 0, 0.34)
    const merged = mergeGeometries([bed, cab])
    bed.dispose()
    cab.dispose()
    return merged
  }, [])
  const material = useMemo(() => new THREE.MeshLambertMaterial({ color: '#f2a93b' }), [])
  const scratch = useMemo(() => ({ dummy: new THREE.Object3D(), next: new THREE.Vector3() }), [])
  useEffect(() => () => { geometry.dispose(); material.dispose() }, [geometry, material])
  useFrame(({ clock }) => {
    const mesh = ref.current
    if (!mesh) return
    const { dummy, next } = scratch
    const limit = visibleUpTo()
    for (let i = 0; i < COUNT; i++) {
      const t = (clock.elapsedTime * 0.012 + i / COUNT) % 1
      curve.getPointAt(t, dummy.position)
      dummy.position.y = Math.max(dummy.position.y, 0.3)
      curve.getPointAt(Math.min(1, t + 0.01), next)
      dummy.lookAt(next)
      dummy.scale.setScalar(dummy.position.x < limit ? 1 : 0)
      dummy.updateMatrix()
      mesh.setMatrixAt(i, dummy.matrix)
    }
    mesh.instanceMatrix.needsUpdate = true
  })
  return <instancedMesh ref={ref} args={[geometry, material, COUNT]} frustumCulled={false} />
}
