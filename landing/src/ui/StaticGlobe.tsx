import { useEffect, useRef } from 'react'

const SIZE = 520
const LAT = (12 * Math.PI) / 180
const LON = (76 * Math.PI) / 180

/** A still Earth drawn without WebGL, for the fallback and reduced-motion hero. */
export function StaticGlobe({ className = '' }: { className?: string }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    let cancelled = false
    const image = new Image()
    image.src = '/earth-day-sm.webp'
    image.onload = () => {
      const ctx = canvas.current?.getContext('2d')
      if (cancelled || !ctx) return
      const source = document.createElement('canvas')
      source.width = image.width
      source.height = image.height
      const sctx = source.getContext('2d')!
      sctx.drawImage(image, 0, 0)
      const src = sctx.getImageData(0, 0, source.width, source.height)
      const out = ctx.createImageData(SIZE, SIZE)
      const r = SIZE / 2 - 2
      for (let py = 0; py < SIZE; py++) {
        for (let px = 0; px < SIZE; px++) {
          const x = (px - SIZE / 2) / r
          const y = (SIZE / 2 - py) / r
          const rr = x * x + y * y
          if (rr > 1) continue
          const z = Math.sqrt(1 - rr)
          const lat = Math.asin(y * Math.cos(LAT) + z * Math.sin(LAT))
          const lon = LON + Math.atan2(x, z * Math.cos(LAT) - y * Math.sin(LAT))
          const u = ((((lon / (2 * Math.PI) + 0.5) % 1) + 1) % 1) * (source.width - 1)
          const v = (0.5 - lat / Math.PI) * (source.height - 1)
          const s = (Math.floor(v) * source.width + Math.floor(u)) * 4
          const light = Math.max(0, Math.min(1, (x * -0.55 + y * 0.42 + z * 0.72 + 0.12) / 0.9)) * 1.25 + 0.05
          const rim = Math.pow(1 - z, 3)
          const edge = Math.min(1, (1 - Math.sqrt(rr)) * r)
          out.data.set(
            [src.data[s] * light + rim * 30, src.data[s + 1] * light + rim * 130, src.data[s + 2] * light + rim * 190, 255 * edge],
            (py * SIZE + px) * 4,
          )
        }
      }
      ctx.putImageData(out, 0, 0)
    }
    return () => {
      cancelled = true
    }
  }, [])
  return (
    <div className={`relative aspect-square ${className}`} aria-hidden>
      <canvas ref={canvas} width={SIZE} height={SIZE} className="size-full rounded-full shadow-[0_0_90px_-10px_rgb(56_189_248/0.45)]" />
      <svg viewBox="0 0 200 200" className="absolute -inset-[12%] size-[124%]" fill="none">
        <ellipse cx="100" cy="100" rx="97" ry="30" transform="rotate(-22 100 100)" stroke="#38BDF8" strokeOpacity=".5" strokeWidth=".5" />
        <path d="M148 58 98 90l10 9 40-41Z" fill="#00D6B2" fillOpacity=".22" />
        <circle cx="103" cy="94" r="7" stroke="#00D6B2" strokeWidth=".7" />
        <circle cx="103" cy="94" r="1.600" fill="#7DFFE6" />
        <g transform="translate(149 57) rotate(38)">
          <rect x="-2.500" y="-3" width="5" height="6" fill="#C99A4B" />
          <path d="M-12-2h8v4h-8zM4-2h8v4H4z" fill="#1B4B86" stroke="#9FB4CC" strokeWidth=".4" />
        </g>
      </svg>
    </div>
  )
}
