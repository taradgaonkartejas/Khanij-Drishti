import { motion } from 'motion/react'
import { LATEST, REGIONS, type Extent, type RegionId } from '../terrain/field'
import { CountUp } from '../ui/CountUp'
import { Illustrative } from '../ui/Illustrative'
import { Logo } from '../ui/Logo'
import { Reveal, RevealLines } from '../ui/Reveal'
import { SiteMap } from '../ui/SiteMap'

const STATS = [
  { label: 'Active detections', value: 128, color: 'text-text' },
  { label: 'High-priority alerts', value: 17, color: 'text-alert' },
  { label: 'Monitored locations', value: 342, color: 'text-text' },
  { label: 'Inspections pending', value: 23, color: 'text-sand' },
]

const DETECTIONS: Array<{ region: RegionId; title: string; place: string; confidence: number; priority: 'High' | 'Medium' | 'Low' }> = [
  { region: 'excursion', title: 'Boundary deviation', place: 'Sample site A, east edge', confidence: 94.8, priority: 'High' },
  { region: 'westPit', title: 'New excavation', place: 'Sample site A, west', confidence: 91.2, priority: 'High' },
  { region: 'sandWest', title: 'Sand encroachment', place: 'River corridor, upstream', confidence: 88.6, priority: 'Medium' },
  { region: 'sandEast', title: 'Sand bar change', place: 'River corridor, downstream', confidence: 72.3, priority: 'Low' },
]
const PRIORITY = { High: 'text-alert', Medium: 'text-sand', Low: 'text-sky' }

const thumbnail = (id: RegionId): Extent => {
  const { cx, cz } = REGIONS[id]
  return { minX: cx - 8, maxX: cx + 8, minZ: cz - 6, maxZ: cz + 6 }
}

const panel = {
  hidden: { opacity: 0, y: 26 },
  shown: { opacity: 1, y: 0, transition: { duration: 0.7, ease: [0.16, 1, 0.3, 1] as const } },
}
const PANEL = 'min-w-0 rounded-lg border border-white/10 bg-ink-2'

export function Dashboard() {
  return (
    <section id="solutions" tabIndex={-1} aria-labelledby="dashboard-title" className="shell py-24 lg:py-40">
      <div className="grid gap-5 lg:grid-cols-2 lg:items-end">
        <RevealLines id="dashboard-title" lines={['The whole district,', 'on one screen.']} className="display" />
        <Reveal delay={0.1} className="lg:justify-self-end">
          <p className="lede max-w-md">Officers start the day with what changed, how sure the system is, and what still needs someone on the ground.</p>
        </Reveal>
      </div>

      <motion.div
        initial="hidden"
        whileInView="shown"
        viewport={{ once: true, margin: '-12%' }}
        variants={{ shown: { transition: { staggerChildren: 0.09 } } }}
        className="mt-12 overflow-hidden rounded-2xl border border-white/15 bg-[#081522] shadow-[0_60px_140px_-50px_rgb(0_214_178/0.28)] lg:mt-20"
      >
        <div className="flex h-12 items-center gap-4 border-b border-white/10 bg-surface/70 px-4">
          <span className="flex gap-1.5" aria-hidden>
            {[0, 1, 2].map((i) => <span key={i} className="size-2.5 rounded-full bg-white/18" />)}
          </span>
          <span className="data mx-auto hidden rounded-md bg-ink/70 px-10 py-1 text-xs text-muted sm:block">khanijdrishti / district overview</span>
          <Illustrative className="ml-auto sm:ml-0">Illustrative data</Illustrative>
        </div>

        <div className="p-3 sm:p-5 lg:p-6">
          <motion.div variants={panel} className="mb-4 flex items-center justify-between px-1">
            <Logo className="origin-left scale-90" />
            <span className="text-sm text-muted">District overview</span>
          </motion.div>
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-12 lg:gap-4">
            <motion.dl variants={panel} className={`${PANEL} grid grid-cols-2 lg:col-span-12 lg:grid-cols-4`}>
              {STATS.map(({ label, value, color }, i) => (
                <div key={label} className={`p-4 lg:p-6 ${i % 2 ? 'border-l border-white/10' : ''} ${i > 1 ? 'border-t border-white/10 lg:border-t-0' : ''} ${i === 2 ? 'lg:border-l' : ''}`}>
                  <dt className="text-[0.8rem] text-muted sm:text-sm">{label}</dt>
                  <dd className={`data mt-1.5 text-3xl font-semibold lg:text-[2.75rem] lg:leading-none ${color}`}><CountUp value={value} /></dd>
                </div>
              ))}
            </motion.dl>
            <motion.div variants={panel} className={`${PANEL} p-4 lg:col-span-7 lg:p-5`}><Heatmap /></motion.div>
            <motion.div variants={panel} className={`${PANEL} p-4 lg:col-span-5 lg:p-5`}>
              <h3 className="font-semibold">Recent AI detections</h3>
              <ul className="mt-2">
                {DETECTIONS.map((d, i) => (
                  <motion.li key={d.region} variants={panel} className="flex items-center gap-3.5 border-t border-white/10 py-3 first:border-0">
                    <SiteMap extent={thumbnail(d.region)} state={LATEST} detections={[d.region]} resolution={96} label={`Map thumbnail: ${d.title}`} className="h-14 w-[4.6rem] shrink-0 rounded-md" />
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-[0.95rem] font-semibold">{d.title}</p>
                      <p className="truncate text-[0.8rem] text-muted">{d.place}</p>
                      <div className="mt-1.5 h-1 rounded-full bg-white/10" aria-hidden>
                        <motion.div className="h-full origin-left rounded-full bg-teal" initial={{ scaleX: 0 }} whileInView={{ scaleX: d.confidence / 100 }} viewport={{ once: true }} transition={{ duration: 1, delay: 0.5 + i * 0.12 }} />
                      </div>
                    </div>
                    <div className="text-right">
                      <p className="data text-sm font-semibold"><span className="sr-only">Confidence </span>{d.confidence}%</p>
                      <p className={`text-xs font-semibold ${PRIORITY[d.priority]}`}>{d.priority}</p>
                    </div>
                  </motion.li>
                ))}
              </ul>
            </motion.div>
          </div>
        </div>
      </motion.div>
    </section>
  )
}

const COLS = 17
const ROWS = 9
const R = 17
const RAMP = ['#10293c', '#0f4350', '#0b6766', '#06947f', '#00d6b2', '#9dfbe6']
const HOTSPOTS = [[4.2, 2.6, 1], [11.6, 5.4, 1.1], [13.6, 1.8, 0.7], [7.4, 7, 0.6]]

const CELLS = Array.from({ length: COLS * ROWS }, (_, i) => {
  const col = i % COLS
  const row = Math.floor(i / COLS)
  const level = Math.min(1, HOTSPOTS.reduce((sum, [x, y, s]) => sum + s * Math.exp(-((col - x) ** 2 + (row - y) ** 2 * 1.3) / 5.5), 0.06 + 0.1 * Math.abs(Math.sin(col * 2.3 + row * 4.1))))
  // Trim the corners so the grid reads as a district, not a rectangle.
  const inside = ((col - 8) / 9.1) ** 2 + ((row - 4) / 5.2) ** 2 + 0.12 * Math.sin(col * 1.7 + row) < 1
  return { x: 22 + col * R * 1.76 + (row % 2) * R * 0.88, y: 22 + row * R * 1.53, level, inside }
}).filter((cell) => cell.inside)

const hex = (x: number, y: number) =>
  Array.from({ length: 6 }, (_, k) => {
    const a = (Math.PI / 3) * k + Math.PI / 6
    return `${(x + Math.cos(a) * (R - 1.4)).toFixed(1)},${(y + Math.sin(a) * (R - 1.4)).toFixed(1)}`
  }).join(' ')

function Heatmap() {
  return (
    <figure className="flex h-full flex-col">
      <figcaption className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold">Mining activity heatmap</h3>
        <span className="flex items-center gap-2 text-xs text-muted">
          Quieter
          <span className="flex" aria-hidden>{RAMP.map((c) => <span key={c} className="h-2 w-4" style={{ background: c }} />)}</span>
          Busier
        </span>
      </figcaption>
      <motion.svg
        viewBox="0 0 540 254"
        className="mt-4 w-full flex-1"
        role="img"
        aria-label="Hexagonal heatmap of a sample district with two main clusters of mining activity"
        initial="hidden"
        whileInView="shown"
        viewport={{ once: true, margin: '-10%' }}
        variants={{ shown: { transition: { staggerChildren: 0.004, delayChildren: 0.25 } } }}
      >
        {CELLS.map(({ x, y, level }) => (
          <motion.polygon
            key={`${x}-${y}`}
            points={hex(x, y)}
            fill={RAMP[Math.min(RAMP.length - 1, Math.floor(level * RAMP.length))]}
            stroke={level > 0.93 ? '#ff6a4d' : 'none'}
            strokeWidth="2"
            variants={{ hidden: { opacity: 0 }, shown: { opacity: 1 } }}
          />
        ))}
      </motion.svg>
    </figure>
  )
}
