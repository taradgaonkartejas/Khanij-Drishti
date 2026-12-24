import { Camera, Check, MapPin, Navigation, Send } from 'lucide-react'
import { motion } from 'motion/react'
import type { ReactNode } from 'react'
import { LATEST, type Extent } from '../terrain/field'
import { Illustrative } from '../ui/Illustrative'
import { RevealLines } from '../ui/Reveal'
import { SiteMap } from '../ui/SiteMap'

const OFFICER = ['Review AI detections', 'Monitor district mining activity', 'Manage compliance cases', 'Assign Flying Squads', 'Review field evidence']
const SQUAD = ['Receive inspection assignments', 'Navigate to assigned sites', 'Complete field checklists', 'Capture GPS-tagged photographs', 'Submit inspection reports']

const CASE_MAP: Extent = { minX: -8, maxX: 27, minZ: -19, maxZ: 4 }
const ROUTE_MAP: Extent = { minX: 6, maxX: 32, minZ: -15, maxZ: 5 }

export function Field() {
  return (
    <section aria-labelledby="field-title" className="border-t border-white/8 bg-ink-2 py-24 lg:py-40">
      <div className="shell">
        <RevealLines id="field-title" lines={['One finding.', 'Two teams, same evidence.']} className="display" />
        <div className="mt-12 grid gap-5 lg:mt-20">
          <Panel title="Mining Officer Portal" points={OFFICER} accent="bg-teal" preview={<OfficerPreview />} />
          <Panel title="Flying Squad Portal" points={SQUAD} accent="bg-sky" preview={<SquadPreview />} flip />
        </div>
      </div>
    </section>
  )
}

function Panel({ title, points, preview, accent, flip = false }: { title: string; points: string[]; preview: ReactNode; accent: string; flip?: boolean }) {
  return (
    <motion.article
      initial={{ opacity: 0, y: 50 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: '-10%' }}
      transition={{ duration: 0.9, ease: [0.16, 1, 0.3, 1] }}
      className="grid overflow-hidden rounded-2xl border border-white/10 bg-ink lg:grid-cols-12"
    >
      <div className={`self-center p-7 lg:p-12 ${flip ? 'lg:order-2 lg:col-span-6' : 'lg:col-span-5'}`}>
        <h3 className="text-3xl font-semibold tracking-[-0.03em] lg:text-[2.6rem] lg:leading-tight">{title}</h3>
        <ul className="mt-6 lg:mt-8">
          {points.map((point) => (
            <li key={point} className="flex items-center gap-4 border-t border-white/10 py-3 text-[1.02rem] text-[#cbd7e4] lg:py-3.5">
              <span className={`h-1.5 w-4 rounded-full ${accent}`} aria-hidden />
              {point}
            </li>
          ))}
        </ul>
      </div>
      <div className={`relative overflow-hidden bg-surface/50 ${flip ? 'lg:col-span-6' : 'lg:col-span-7'}`}>{preview}</div>
    </motion.article>
  )
}

function OfficerPreview() {
  return (
    <div className="flex h-full flex-col justify-center p-4 pt-6 sm:p-8 lg:p-10">
      <motion.div whileHover={{ y: -4 }} className="overflow-hidden rounded-xl border border-white/15 bg-ink-2 shadow-2xl">
        <div className="flex items-center justify-between gap-3 border-b border-white/10 px-4 py-3">
          <p className="text-sm font-semibold">Boundary deviation, sample site A</p>
          <Illustrative>Illustrative</Illustrative>
        </div>
        <SiteMap extent={CASE_MAP} state={LATEST} detections={['excursion', 'mainPit']} lease label="Case map with the lease boundary and an excavation beyond its east edge" className="aspect-[16/9]" />
        <div className="grid grid-cols-3 divide-x divide-white/10 border-b border-white/10 text-sm">
          {[['Confidence', '94.8%'], ['Outside lease', '2.4 ha'], ['Priority', 'High']].map(([k, v]) => (
            <div key={k} className="px-3 py-3 sm:px-4">
              <p className="text-xs text-muted">{k}</p>
              <p className="data mt-0.5 font-semibold">{v}</p>
            </div>
          ))}
        </div>
        <div className="flex flex-wrap gap-2 p-3 text-sm font-semibold sm:p-4" aria-hidden>
          <span className="rounded-md bg-teal px-3.5 py-2 text-ink">Assign Flying Squad</span>
          <span className="rounded-md border border-white/20 px-3.5 py-2">Create case</span>
          <span className="px-2 py-2 text-muted">Dismiss</span>
        </div>
      </motion.div>
    </div>
  )
}

function SquadPreview() {
  const checklist = ['Reached the marked location', 'Pit edge photographed', 'Equipment on site recorded']
  return (
    <div className="flex h-full items-end justify-center gap-5 px-5 pt-10 lg:pt-14">
      <motion.div whileHover={{ y: -6 }} className="w-full max-w-[18.5rem] rounded-t-[2rem] border border-b-0 border-white/20 bg-[#050c16] p-2 pb-0 shadow-2xl">
        <div className="overflow-hidden rounded-t-[1.55rem] bg-ink-2">
          <div className="relative">
            <SiteMap extent={ROUTE_MAP} state={LATEST} detections={['excursion']} label="Phone map showing the route to the assigned site" className="h-52" />
            <svg viewBox="0 0 260 200" preserveAspectRatio="xMidYMid slice" className="absolute inset-0 size-full" fill="none" aria-hidden>
              <path d="M262 122C226 118 196 132 172 142s-44 6-56-14" stroke="#07111f" strokeWidth="8" strokeLinecap="round" />
              <path d="M262 122C226 118 196 132 172 142s-44 6-56-14" stroke="#38bdf8" strokeWidth="4" strokeLinecap="round" strokeDasharray="8 6" style={{ animation: 'flow 1.6s linear infinite' }} />
            </svg>
            <MapPin className="absolute left-[42%] top-[50%] text-white" fill="#ff4d3d" size={26} aria-hidden />
            <span className="glass absolute left-3 top-3 flex items-center gap-2 rounded-md px-2.5 py-1.5 text-xs font-semibold"><Navigation size={13} className="text-sky" />Assigned site</span>
          </div>
          <div className="p-4">
            <div className="flex items-baseline justify-between"><p className="font-semibold">Inspection checklist</p><Illustrative>Sample</Illustrative></div>
            <ul className="mt-3 space-y-2.5 text-sm">
              {checklist.map((item, i) => (
                <li key={item} className="flex items-center gap-2.5">
                  <motion.span
                    initial={{ scale: 0.5, opacity: 0 }}
                    whileInView={{ scale: 1, opacity: 1 }}
                    viewport={{ once: true }}
                    transition={{ delay: 0.5 + i * 0.25, type: 'spring', stiffness: 400, damping: 18 }}
                    className={`grid size-5 place-items-center rounded ${i < 2 ? 'bg-teal text-ink' : 'border border-white/30'}`}
                  >
                    {i < 2 && <Check size={13} strokeWidth={3} />}
                  </motion.span>
                  {item}
                </li>
              ))}
            </ul>
            <div className="mt-4 grid grid-cols-2 gap-2 text-xs font-semibold" aria-hidden>
              <span className="flex items-center justify-center gap-2 rounded-md border border-white/20 py-2.5"><Camera size={14} />Add photo</span>
              <span className="flex items-center justify-center gap-2 rounded-md bg-sky py-2.5 text-ink"><Send size={14} />Submit</span>
            </div>
          </div>
        </div>
      </motion.div>
      <motion.figure
        initial={{ opacity: 0, x: 40 }}
        whileInView={{ opacity: 1, x: 0 }}
        viewport={{ once: true }}
        transition={{ duration: 0.9, delay: 0.3 }}
        className="mb-14 hidden w-48 overflow-hidden rounded-xl border border-white/15 bg-ink-2 shadow-2xl xl:block"
      >
        <SiteMap extent={{ minX: 9, maxX: 22, minZ: -14, maxZ: -4 }} state={LATEST} resolution={160} label="Sample evidence image of the pit" className="aspect-[4/3]" />
        <figcaption className="p-3 text-xs leading-relaxed text-muted">
          GPS-tagged evidence
          <span className="data mt-0.5 block text-teal">19.9487° N, 79.3121° E</span>
        </figcaption>
      </motion.figure>
    </div>
  )
}
