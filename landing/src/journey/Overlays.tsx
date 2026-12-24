import { Mountain, Ruler, ScanSearch, ShieldAlert, Target } from 'lucide-react'
import type { ReactNode, RefObject } from 'react'
import type { LabelLayer } from '../three/labelLayer'
import { Illustrative } from '../ui/Illustrative'
import { FINDING } from './content'

const GLOBE_LABELS = [
  { id: 'region', title: '19.95° N, 79.30° E', note: 'Region under watch', tone: 'text-teal', place: 'bottom-6 left-6', stem: 'bottom-0 left-0 rotate-[45deg]' },
  { id: 'change', title: 'Excavation change', note: 'Sent for review', tone: 'text-dig', place: 'bottom-8 right-6', stem: 'bottom-0 left-0 -rotate-[45deg]' },
  { id: 'river', title: 'River corridor', note: 'Sand monitoring', tone: 'text-sand', place: 'bottom-10 left-8', stem: 'bottom-0 left-0 rotate-[40deg]' },
] as const

const MARKERS = [
  { id: 'westPit', title: 'Excavation', score: '91.2%', color: '#ff6a4d' },
  { id: 'excursion', title: 'Excavation', score: `${FINDING.confidence}%`, color: '#ff4d3d' },
  { id: 'sandWest', title: 'Sand', score: '88.6%', color: '#ffc247' },
  { id: 'sandEast', title: 'Sand', score: '86.3%', color: '#ffc247' },
] as const

const COORDINATES = [
  { id: 'coordA', text: '19.9512° N' },
  { id: 'coordB', text: '79.3040° E' },
  { id: 'coordC', text: '79.3265° E' },
  { id: 'coordD', text: '19.9438° N' },
] as const

const hidden = 'absolute left-0 top-0 will-change-transform opacity-0 invisible'

/** Labels that the 3D scene positions every frame. */
export function SceneLabels({ labels }: { labels: LabelLayer }) {
  return (
    <div className="pointer-events-none absolute inset-0 overflow-hidden" aria-hidden>
      {GLOBE_LABELS.map(({ id, title, note, tone, place, stem }) => (
        <div key={id} ref={labels.register(id)} className={`${hidden} ${id === 'region' ? '' : 'max-lg:!hidden'}`}>
          <span className={`absolute h-10 w-px origin-bottom bg-white/50 ${stem}`} />
          <div className={`glass absolute whitespace-nowrap rounded-md px-3 py-2 ${place}`}>
            <p className={`text-[0.8rem] font-semibold leading-tight ${tone} ${id === 'region' ? 'data' : ''}`}>{title}</p>
            <p className="mt-0.5 text-[0.72rem] text-muted">{note}</p>
          </div>
        </div>
      ))}
      {MARKERS.map(({ id, title, score, color }) => (
        <div key={id} ref={labels.register(id)} className={hidden}>
          <div className="absolute -translate-x-1/2 -translate-y-full">
            <div className="flex items-center gap-2 whitespace-nowrap rounded-md border bg-ink/85 px-2.5 py-1.5 text-xs font-semibold" style={{ borderColor: color }}>
              <span className="size-1.5 rounded-full" style={{ background: color }} />
              {title}
              <span className="data font-medium" style={{ color }}>{score}</span>
            </div>
            <span className="mx-auto block h-7 w-px" style={{ background: color }} />
          </div>
        </div>
      ))}
      {COORDINATES.map(({ id, text }) => (
        <span key={id} ref={labels.register(id)} className={`${hidden} data whitespace-nowrap text-[0.68rem] text-[#7fe9d8]`}>
          <span className="absolute -top-5 left-1.5">{text}</span>
        </span>
      ))}
    </div>
  )
}

export interface ReadoutRefs {
  confidence: RefObject<HTMLSpanElement | null>
  area: RefObject<HTMLSpanElement | null>
  volume: RefObject<HTMLSpanElement | null>
}

function Card({ icon, children, className = '', cardRef }: { icon: ReactNode; children: ReactNode; className?: string; cardRef: (el: HTMLElement | null) => void }) {
  return (
    <div ref={cardRef} className={`glass invisible flex items-center gap-3 rounded-lg px-3 py-2.5 sm:gap-3.5 sm:px-4 sm:py-3.5 ${className}`}>
      {icon}
      <div className="min-w-0">{children}</div>
    </div>
  )
}

/** The five finding cards that arrive as the camera closes in. */
export function FindingCards({ readouts, setCard }: { readouts: ReadoutRefs; setCard: (index: number) => (el: HTMLElement | null) => void }) {
  const label = 'text-[0.72rem] leading-tight text-muted sm:text-[0.8rem]'
  const value = 'data mt-1 text-[1.05rem] font-semibold leading-none sm:text-[1.4rem]'
  const icon = 'size-5 shrink-0'
  return (
    <div className="grid w-full grid-cols-2 gap-2 lg:w-[19rem] lg:grid-cols-1 lg:gap-3">
      <Card cardRef={setCard(0)} icon={<ScanSearch className={`${icon} text-teal`} />} className="col-span-2 lg:col-span-1">
        <p className="text-sm font-semibold sm:text-base">AI Detection Identified</p>
        <Illustrative>Illustrative figures</Illustrative>
      </Card>
      <Card cardRef={setCard(1)} icon={<Target className={`${icon} text-teal`} />} className="lg:-ml-10">
        <p className={label}>Confidence</p>
        <p className={value}><span ref={readouts.confidence}>{FINDING.confidence}</span>%</p>
      </Card>
      <Card cardRef={setCard(2)} icon={<Ruler className={`${icon} text-sky`} />}>
        <p className={label}>Excavation Area</p>
        <p className={value}><span ref={readouts.area}>{FINDING.areaHectares}</span> <span className="text-[0.75em]">Hectares</span></p>
      </Card>
      <Card cardRef={setCard(3)} icon={<Mountain className={`${icon} text-dig`} />} className="lg:-ml-10">
        <p className={label}>Estimated Volume Change</p>
        <p className={value}><span ref={readouts.volume}>{FINDING.volumeCubicMetres.toLocaleString('en-IN')}</span> m³</p>
      </Card>
      <Card cardRef={setCard(4)} icon={<ShieldAlert className={`${icon} text-alert`} />} className="!border-alert/50">
        <p className="text-[0.8rem] font-semibold leading-tight text-[#ffb3a3] sm:text-base">Boundary Deviation Detected</p>
      </Card>
    </div>
  )
}
