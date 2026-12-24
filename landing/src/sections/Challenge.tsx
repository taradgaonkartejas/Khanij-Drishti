import { motion } from 'motion/react'
import type { ReactNode } from 'react'
import { Illustrative } from '../ui/Illustrative'
import { RevealLines } from '../ui/Reveal'

const CARDS = [
  {
    title: 'Illegal Mining',
    points: ['Identify unauthorized excavation activities.', 'Detect changes outside registered lease boundaries.'],
    art: <LeaseArt />,
    className: 'lg:col-span-7 lg:row-span-2',
    artClass: 'aspect-[16/10] lg:aspect-auto lg:flex-1',
    tone: 'hover:border-alert/50',
  },
  {
    title: 'Sand Encroachment',
    points: ['Monitor river corridors.', 'Identify suspicious changes in sand deposition and extraction patterns.'],
    art: <RiverArt />,
    className: 'lg:col-span-5',
    artClass: 'h-40',
    tone: 'hover:border-sand/50',
  },
  {
    title: 'Permit Compliance',
    points: ['Compare permitted quantities with AI-derived observations.', 'Identify discrepancies requiring further verification.'],
    art: <PermitArt />,
    className: 'lg:col-span-5',
    artClass: 'h-40',
    tone: 'hover:border-sky/50',
  },
]

export function Challenge() {
  return (
    <section id="challenge" tabIndex={-1} aria-labelledby="challenge-title" className="shell py-24 lg:py-40">
      <RevealLines id="challenge-title" lines={["Mining activity doesn't wait.", 'Neither should monitoring.']} className="display" />
      <div className="mt-12 grid gap-4 lg:mt-20 lg:grid-cols-12 lg:gap-5">
        {CARDS.map((card, i) => (
          <motion.article
            key={card.title}
            initial={{ opacity: 0, y: 44 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, margin: '-8%' }}
            transition={{ duration: 0.8, delay: i * 0.1, ease: [0.16, 1, 0.3, 1] }}
            whileHover={{ y: -5 }}
            className={`flex flex-col overflow-hidden rounded-xl border border-white/10 bg-ink-2 transition-colors ${card.className} ${card.tone}`}
          >
            <div className={`relative overflow-hidden bg-[#0a1c2d] ${card.artClass}`}>{card.art}</div>
            <div className="p-6 lg:p-7">
              <h3 className={`font-semibold tracking-[-0.02em] ${i === 0 ? 'text-2xl lg:text-4xl' : 'text-2xl'}`}>{card.title}</h3>
              <ul className="mt-3 space-y-1.5 leading-relaxed text-muted">
                {card.points.map((point) => <li key={point}>{point}</li>)}
              </ul>
            </div>
          </motion.article>
        ))}
      </div>
    </section>
  )
}

function Art({ box, children }: { box: string; children: ReactNode }) {
  return <svg viewBox={box} preserveAspectRatio="xMidYMid slice" className="absolute inset-0 size-full" fill="none" aria-hidden>{children}</svg>
}

const CONTOURS = [0, 1, 2, 3, 4, 5, 6]

/** Excavation spreading past a dashed lease line. */
function LeaseArt() {
  return (
    <Art box="0 0 640 400">
      {CONTOURS.map((i) => (
        <path key={i} d={`M-20 ${330 - i * 52}C120 ${270 - i * 50} 210 ${372 - i * 58} 330 ${300 - i * 44}S560 ${348 - i * 62} 670 ${276 - i * 46}`} stroke="#3c6a86" strokeOpacity={0.5 - i * 0.045} />
      ))}
      <g style={{ transformOrigin: '330px 205px', animation: 'grow 7s cubic-bezier(.4,0,.2,1) infinite alternate' }}>
        <path d="M208 212c4-54 52-88 112-90 48-2 86 14 124 22 44 10 66 40 58 76-9 42-62 62-124 66-84 6-176-6-170-74Z" fill="#ff6a4d" fillOpacity=".16" stroke="#ff6a4d" strokeWidth="2.500" />
        <path d="M244 211c4-36 38-58 80-60 36-2 66 10 94 17 28 8 42 25 37 46-6 26-42 38-84 41-62 4-131-4-127-44Z" stroke="#ff8a3d" strokeOpacity=".7" strokeWidth="1.500" />
        <path d="M284 210c4-20 26-31 54-32 40-2 84 12 80 32-4 16-38 22-70 23-40 2-67-5-64-23Z" stroke="#ff8a3d" strokeOpacity=".45" strokeWidth="1.500" />
      </g>
      <path d="m150 84 262-18 22 252-274 14L150 84Z" fill="#38bdf8" fillOpacity=".05" stroke="#5fe3ff" strokeWidth="2" strokeDasharray="8 6" style={{ animation: 'flow 3s linear infinite' }} />
      {[[150, 84], [412, 66], [434, 318], [160, 332]].map(([x, y]) => <rect key={x} x={x - 4} y={y - 4} width="8" height="8" fill="#07111f" stroke="#5fe3ff" strokeWidth="2" />)}
      <text x="164" y="112" fill="#8feaff" fontSize="14" fontWeight="600">Registered lease</text>
      <text x="512" y="196" fill="#ffb3a3" fontSize="14" fontWeight="600">Outside</text>
    </Art>
  )
}

/** River with a sand bar creeping into the channel. */
function RiverArt() {
  return (
    <Art box="0 0 480 160">
      <path d="M-10 96C70 40 150 52 220 88s150 44 280-14" stroke="#14506b" strokeWidth="58" />
      {[-14, 0, 14].map((o) => (
        <path key={o} d={`M-10 ${96 + o}C70 ${40 + o} 150 ${52 + o} 220 ${88 + o}s150 44 280-14`} stroke="#5cc8ee" strokeOpacity=".45" strokeWidth="1.500" strokeDasharray="16 12" style={{ animation: `flow ${2.4 + Math.abs(o) / 20}s linear infinite` }} />
      ))}
      <g style={{ transformOrigin: '250px 72px', animation: 'grow 6s ease-in-out infinite alternate' }}>
        <path d="M168 58c30-18 92-6 128 12 28 14 46 30 24 38-34 10-90-2-124-18-24-12-44-24-28-32Z" fill="#ffc247" fillOpacity=".85" />
        <path d="M156 54c36-24 104-10 146 10 34 18 56 40 28 50-40 12-102-4-140-22-28-14-52-28-34-38Z" stroke="#ffc247" strokeWidth="1.500" strokeDasharray="5 5" />
      </g>
    </Art>
  )
}

/** Permitted against observed quantity. */
function PermitArt() {
  const bar = 'h-3 origin-left rounded-sm'
  const grow = { initial: { scaleX: 0 }, whileInView: { scaleX: 1 }, viewport: { once: true } }
  return (
    <div className="absolute inset-0 flex flex-col justify-center gap-4 px-6 lg:px-7" aria-hidden>
      <div>
        <p className="mb-1.5 text-xs text-muted">Permitted quantity</p>
        <motion.div {...grow} transition={{ duration: 1, delay: 0.3 }} className={`${bar} w-[58%] bg-sky`} />
      </div>
      <div>
        <p className="mb-1.5 text-xs text-muted">Observed from orbit</p>
        <div className="flex gap-0.5">
          <motion.div {...grow} transition={{ duration: 1, delay: 0.5 }} className={`${bar} w-[58%] bg-teal`} />
          <motion.div {...grow} transition={{ duration: 0.6, delay: 1.4 }} className={`${bar} w-[22%] bg-[repeating-linear-gradient(135deg,var(--color-dig)_0_4px,transparent_4px_7px)]`} />
        </div>
      </div>
      <Illustrative className="absolute right-6 top-4">Illustrative</Illustrative>
    </div>
  )
}
