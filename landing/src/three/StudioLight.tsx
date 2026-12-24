import { Environment, Lightformer } from '@react-three/drei'

/** Lights plus a locally generated reflection map, so nothing is fetched from a CDN. */
export function StudioLight() {
  return (
    <>
      <ambientLight intensity={0.35} color="#9cc4e8" />
      <directionalLight position={[-6, 6, 4]} intensity={2.6} color="#ffe6c4" />
      <Environment resolution={64} frames={1}>
        <color attach="background" args={['#0a1626']} />
        <Lightformer intensity={5} color="#ffe9cc" position={[-4, 4, 2]} scale={[4, 4, 1]} />
        <Lightformer intensity={2.4} color="#38bdf8" position={[5, 1, 3]} scale={[2, 6, 1]} />
        <Lightformer intensity={1.2} color="#00d6b2" position={[0, -5, 0]} scale={[8, 8, 1]} rotation-x={Math.PI / 2} />
      </Environment>
    </>
  )
}
