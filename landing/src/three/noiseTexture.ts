import * as THREE from 'three'

/** Tileable noise: R,G hold a gradient for detail normals, B holds value. */
export function createNoiseTexture(size = 256): THREE.DataTexture {
  const value = new Float32Array(size * size)
  let amp = 0.5
  for (let cells = 8; cells <= 128; cells *= 2) {
    const lattice = Float32Array.from({ length: cells * cells }, (_, i) => {
      const s = Math.sin(i * 127.1 + cells * 311.7) * 43758.5453
      return s - Math.floor(s)
    })
    for (let y = 0; y < size; y++) {
      for (let x = 0; x < size; x++) {
        const gx = (x / size) * cells
        const gy = (y / size) * cells
        const ix = Math.floor(gx)
        const iy = Math.floor(gy)
        const fx = gx - ix
        const fy = gy - iy
        const ux = fx * fx * (3 - 2 * fx)
        const uy = fy * fy * (3 - 2 * fy)
        const at = (a: number, b: number) => lattice[(b % cells) * cells + (a % cells)]
        const top = at(ix, iy) + (at(ix + 1, iy) - at(ix, iy)) * ux
        const bottom = at(ix, iy + 1) + (at(ix + 1, iy + 1) - at(ix, iy + 1)) * ux
        value[y * size + x] += amp * (top + (bottom - top) * uy)
      }
    }
    amp *= 0.55
  }
  const data = new Uint8Array(size * size * 4)
  const v = (x: number, y: number) => value[((y + size) % size) * size + ((x + size) % size)]
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const i = (y * size + x) * 4
      data[i] = Math.max(0, Math.min(255, 128 + (v(x - 1, y) - v(x + 1, y)) * 900))
      data[i + 1] = Math.max(0, Math.min(255, 128 + (v(x, y - 1) - v(x, y + 1)) * 900))
      data[i + 2] = Math.max(0, Math.min(255, v(x, y) * 255))
      data[i + 3] = 255
    }
  }
  const texture = new THREE.DataTexture(data, size, size, THREE.RGBAFormat)
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping
  texture.magFilter = THREE.LinearFilter
  texture.minFilter = THREE.LinearMipmapLinearFilter
  texture.generateMipmaps = true
  texture.anisotropy = 4
  texture.needsUpdate = true
  return texture
}
