import { noise, sampleSite, SUN, type Extent, type SiteState } from './field'

type Rgb = [number, number, number]
const mix = (a: Rgb, b: Rgb, t: number): Rgb => {
  const k = Math.min(1, Math.max(0, t))
  return [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k]
}

/** Top-down shaded picture of the site: the 2D twin of the WebGL terrain. */
export function shadeSite(width: number, height: number, extent: Extent, state: SiteState): ImageData {
  const image = new ImageData(width, height)
  const dx = (extent.maxX - extent.minX) / width
  const dz = (extent.maxZ - extent.minZ) / height
  const samples = Array.from({ length: (width + 1) * (height + 1) }, (_, i) =>
    sampleSite(extent.minX + (i % (width + 1)) * dx, extent.minZ + Math.floor(i / (width + 1)) * dz, state),
  )
  const sunLength = Math.hypot(...SUN)
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const i = y * (width + 1) + x
      const s = samples[i]
      const wx = extent.minX + x * dx
      const wz = extent.minZ + y * dz
      const nx = (s.height - samples[i + 1].height) / dx
      const nz = (s.height - samples[i + width + 1].height) / dz
      const light = Math.max(0, (nx * SUN[0] + SUN[1] + nz * SUN[2]) / (Math.hypot(nx, 1, nz) * sunLength))
      const grain = noise(wx * 2.2, wz * 2.2)
      const patch = noise(Math.floor(wx / 3.2) * 5.1, Math.floor(wz / 2.4) * 3.7)
      const wood = noise(wx * 0.13 + 40, wz * 0.13) + noise(wx * 0.4, wz * 0.4 + 9) * 0.5
      let c: Rgb = mix([92, 88, 54], [58, 78, 46], patch)
      c = mix(c, [30, 50, 36], (wood - 0.62) * 7)
      c = mix(c, [118, 100, 80], Math.hypot(nx, nz) - 0.7)
      c = mix([146, 124, 94], c, (s.river + (grain - 0.5) * 0.8) / 1.2)
      if (s.river < 0) c = [16, 48, 60]
      if (s.works < 0.1) c = [150, 118, 84]
      if (s.pit < 0) c = mix([168, 104, 66], [104, 70, 52], -s.height / 3)
      if (s.sand < 0) c = [196, 168, 122]
      const k = (0.35 + 1.15 * light) * (0.9 + grain * 0.2)
      image.data.set([c[0] * k, c[1] * k, c[2] * k, 255], (y * width + x) * 4)
    }
  }
  return image
}
