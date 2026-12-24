import { Eye, EyeOff, Minus, Plus, RotateCcw } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { usePrefersReducedMotion } from '../hooks/useMediaQuery'
import { useNearViewport } from '../hooks/useNearViewport'
import { getCapability } from '../lib/capability'
import { gsap } from '../lib/scroll'
import { LabelLayer } from '../three/labelLayer'
import { Illustrative } from '../ui/Illustrative'
import { Reveal, RevealLines } from '../ui/Reveal'
import { ALL_LAYERS, metricsAt, SURVEYS, type LayerId } from './model'
import type { TwinControls } from './TwinCanvas'
import { TwinFallback } from './TwinFallback'

const TwinCanvas = lazy(() => import('./TwinCanvas'))

const LAYERS: Array<{ id: LayerId; name: string; swatch: string }> = [
  { id: 'terrain', name: 'Terrain', swatch: '#7f9a5b' },
  { id: 'lease', name: 'Lease Boundaries', swatch: '#38e8ff' },
  { id: 'detections', name: 'AI Detections', swatch: '#ff5a3c' },
  { id: 'sand', name: 'Sand Encroachment', swatch: '#ffc247' },
  { id: 'markers', name: 'Inspection Markers', swatch: '#38bdf8' },
]

const SCENE_LABELS = [
  { id: 'excursion', text: 'East pit, outside lease', color: '#ff5a3c' },
  { id: 'westPit', text: 'New excavation', color: '#ff8a3d' },
  { id: 'sand', text: 'Sand bar widening', color: '#ffc247' },
  { id: 'lease', text: 'Registered lease', color: '#38e8ff' },
  { id: 'marker', text: 'GPS inspection point', color: '#38bdf8' },
]

export function DigitalTwin() {
  const { webgl, tier } = getCapability()
  const reducedMotion = usePrefersReducedMotion()
  const section = useRef<HTMLElement>(null)
  const viewport = useRef<HTMLDivElement>(null)
  const mount = useNearViewport(section, { margin: '900px', once: true })
  const active = useNearViewport(viewport)
  const [layers, setLayers] = useState(ALL_LAYERS)
  const [survey, setSurvey] = useState(reducedMotion ? 1 : 0)
  const surveyRef = useRef(survey)
  const controls = useRef<TwinControls | null>(null)
  const labels = useMemo(() => new LabelLayer(), [])
  const tween = useRef<gsap.core.Tween | null>(null)
  const interacted = useRef(false)

  const moveTo = useCallback((value: number) => {
    surveyRef.current = value
    setSurvey(value)
  }, [])
  const glideTo = useCallback(
    (value: number, duration: number) => {
      tween.current?.kill()
      if (reducedMotion) return moveTo(value)
      const state = { v: surveyRef.current }
      tween.current = gsap.to(state, { v: value, duration, ease: 'power2.inOut', onUpdate: () => moveTo(state.v) })
    },
    [moveTo, reducedMotion],
  )

  // Play the comparison once on arrival, unless the visitor is already using it.
  useEffect(() => {
    if (!active || interacted.current || reducedMotion) return
    const timer = window.setTimeout(() => {
      if (interacted.current) return
      interacted.current = true
      glideTo(1, 3)
    }, 1200)
    return () => window.clearTimeout(timer)
  }, [active, glideTo, reducedMotion])
  useEffect(() => () => { tween.current?.kill() }, [])

  const choose = (value: number) => {
    interacted.current = true
    glideTo(value, 1.4)
  }

  const metrics = metricsAt(survey)
  const nearest = survey < 0.02 ? SURVEYS.earlier : survey > 0.98 ? SURVEYS.latest : 'Between surveys'

  return (
    <section ref={section} id="platform" tabIndex={-1} aria-labelledby="twin-title" className="relative overflow-clip bg-[radial-gradient(70%_60%_at_50%_58%,#0d2438,var(--color-ink)_75%)] pt-24 lg:pt-32">
      <div className="shell relative z-10 grid gap-5 lg:grid-cols-[1.9fr_1fr] lg:items-end">
        <RevealLines id="twin-title" lines={['3D Mining Intelligence,', 'survey by survey.']} className="display" />
        <Reveal delay={0.15} className="lg:justify-self-end">
          <p className="lede max-w-md">Turn the site, switch its layers and move between two surveys. The terrain, detections and measurements change together.</p>
        </Reveal>
      </div>

      <div className="relative mt-8 lg:mt-0">
        <div ref={viewport} className="sticky top-16 z-20 h-[44svh] min-h-[17rem] cursor-grab border-b border-white/10 bg-ink active:cursor-grabbing lg:relative lg:top-0 lg:z-auto lg:h-[92svh] lg:border-0 lg:bg-transparent lg:min-h-[46rem]">
          {webgl ? (
            mount && (
              <Suspense fallback={<p className="absolute inset-0 grid place-items-center text-muted">Loading the terrain model</p>}>
                <TwinCanvas layers={layers} survey={surveyRef} labels={labels} tier={tier} active={active} reducedMotion={reducedMotion} controls={controls} />
              </Suspense>
            )
          ) : (
            <div className="shell h-full pt-8"><TwinFallback layers={layers} survey={survey} /></div>
          )}
          {webgl && (
            <div className="pointer-events-none absolute inset-0 overflow-hidden" aria-hidden>
              {SCENE_LABELS.map(({ id, text, color }) => (
                <div key={id} ref={labels.register(id)} className={`invisible absolute left-0 top-0 ${id === 'sand' || id === 'westPit' ? 'max-sm:hidden' : ''}`}>
                  <span className="absolute -translate-x-1/2 -translate-y-full whitespace-nowrap rounded-md border bg-ink/85 px-2.5 py-1 text-xs font-semibold" style={{ borderColor: `${color}99` }}>{text}</span>
                </div>
              ))}
            </div>
          )}
          {webgl && (
            <div className="absolute bottom-3 right-[max(clamp(1.25rem,4vw,3rem),calc((100vw-82rem)/2+3rem))] flex gap-1.5 lg:bottom-40">
              <ViewButton label="Zoom in" onClick={() => controls.current?.zoom(0.8)}><Plus size={18} /></ViewButton>
              <ViewButton label="Zoom out" onClick={() => controls.current?.zoom(1.25)}><Minus size={18} /></ViewButton>
              <ViewButton label="Reset view" onClick={() => controls.current?.reset()}><RotateCcw size={17} /></ViewButton>
            </div>
          )}
        </div>

        <div className="shell pointer-events-none relative z-10 grid gap-3 py-4 lg:absolute lg:inset-0 lg:grid-cols-[15rem_1fr_17.5rem] lg:grid-rows-[1fr_auto] lg:gap-5 lg:py-10">
          <fieldset className="glass pointer-events-auto self-center rounded-xl p-2.5 lg:p-3">
            <legend className="sr-only">Map layers</legend>
            <p className="px-2 pb-1.5 pt-1 text-sm font-semibold" aria-hidden>Layers</p>
            <div className="grid grid-cols-2 gap-x-2 lg:grid-cols-1">
              {LAYERS.map(({ id, name, swatch }) => {
                const on = layers[id]
                return (
                  <button
                    key={id}
                    type="button"
                    aria-pressed={on}
                    onClick={() => setLayers((state) => ({ ...state, [id]: !state[id] }))}
                    className={`flex min-h-11 cursor-pointer items-center gap-2.5 rounded-lg px-2 text-left text-[0.8rem] leading-tight lg:gap-3 lg:text-sm transition-colors hover:bg-white/5 ${on ? 'text-text' : 'text-muted'}`}
                  >
                    <motion.span className="h-5 w-1 rounded-full" animate={{ backgroundColor: on ? swatch : '#33475b', scaleY: on ? 1 : 0.45 }} />
                    <span className="flex-1">{name}</span>
                    <AnimatePresence mode="wait" initial={false}>
                      <motion.span key={String(on)} initial={{ opacity: 0, scale: 0.6 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.6 }} transition={{ duration: 0.12 }}>
                        {on ? <Eye size={16} className="text-teal" /> : <EyeOff size={16} />}
                      </motion.span>
                    </AnimatePresence>
                  </button>
                )
              })}
            </div>
          </fieldset>

          <div className="glass pointer-events-auto self-center rounded-xl p-5 lg:col-start-3" role="group" aria-label="Site measurements">
            <div className="flex items-baseline justify-between gap-3">
              <p className="text-sm font-semibold">East pit, outside lease</p>
              <Illustrative>Illustrative</Illustrative>
            </div>
            <dl className="mt-3 grid grid-cols-2 gap-x-4 lg:grid-cols-1">
              <Metric name="Affected Area" value={metrics.area.toFixed(1)} unit="ha" fill={metrics.area / 2.4} color="#ff6a4d" />
              <Metric name="Excavation Depth" value={metrics.depth.toFixed(1)} unit="m" fill={metrics.depth / 1.9} color="#ff8a3d" />
              <Metric name="Estimated Volume Change" value={Math.round(metrics.volume).toLocaleString('en-IN')} unit="m³" fill={metrics.volume / 18450} color="#ffc247" />
              <Metric name="Detection Confidence" value={metrics.confidence.toFixed(1)} unit="%" fill={metrics.confidence / 100} color="#00d6b2" />
            </dl>
          </div>

          <div className="glass pointer-events-auto order-first rounded-xl px-4 py-3 lg:order-none lg:col-span-3 lg:mx-auto lg:w-full lg:max-w-3xl lg:px-6">
            <div className="flex items-center gap-3 sm:gap-5">
              <DateButton active={survey < 0.02} onClick={() => choose(0)}>{SURVEYS.earlier}</DateButton>
              <input
                type="range"
                min={0}
                max={100}
                value={Math.round(survey * 100)}
                onChange={(event) => {
                  interacted.current = true
                  tween.current?.kill()
                  moveTo(Number(event.target.value) / 100)
                }}
                aria-label="Compare surveys"
                aria-valuetext={nearest === 'Between surveys' ? `${Math.round(survey * 100)}% of the way from ${SURVEYS.earlier} to ${SURVEYS.latest}` : nearest}
                className="timeline min-w-0"
                style={{ ['--fill' as string]: `${survey * 100}%` }}
              />
              <DateButton active={survey > 0.98} onClick={() => choose(1)}>{SURVEYS.latest}</DateButton>
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}

function ViewButton({ label, onClick, children }: { label: string; onClick: () => void; children: ReactNode }) {
  return (
    <motion.button type="button" aria-label={label} onClick={onClick} whileTap={{ scale: 0.92 }} className="glass grid size-11 cursor-pointer place-items-center rounded-lg text-text hover:border-teal/60">
      {children}
    </motion.button>
  )
}

function DateButton({ active, onClick, children }: { active: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" aria-pressed={active} onClick={onClick} className={`min-h-11 shrink-0 cursor-pointer rounded-md px-1.5 text-sm font-semibold transition-colors ${active ? 'text-teal' : 'text-muted hover:text-text'}`}>
      {children}
    </button>
  )
}

function Metric({ name, value, unit, fill, color }: { name: string; value: string; unit: string; fill: number; color: string }) {
  return (
    <div className="border-t border-white/10 py-3 first:border-0 max-lg:[&:nth-child(2)]:border-0">
      <dt className="text-[0.8rem] text-muted">{name}</dt>
      <dd className="data mt-1 text-xl font-semibold lg:text-2xl">
        {value}<span className="ml-1 text-[0.6em] text-muted">{unit}</span>
      </dd>
      <span className="mt-2 block h-0.5 bg-white/10" aria-hidden>
        <span className="block h-full origin-left" style={{ background: color, transform: `scaleX(${fill})` }} />
      </span>
    </div>
  )
}
