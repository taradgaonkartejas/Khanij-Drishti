import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type PointerEvent } from 'react'
import { useNearViewport } from '../hooks/useNearViewport'
import type { QualityTier } from '../lib/capability'
import { gsap, ScrollTrigger, scrollToPosition, scrollToSection } from '../lib/scroll'
import { LabelLayer } from '../three/labelLayer'
import { CHAPTERS } from './content'
import type { PointerState } from './GlobeAct'
import { HeroCopy } from './Hero'
import { FindingCards, SceneLabels } from './Overlays'
import { createRig } from './rig'
import { buildJourneyTimeline, PASS_START } from './timeline'

const JourneyCanvas = lazy(() => import('./JourneyCanvas'))

/** Pinned scroll experience: orbit, descent, satellite pass, finding. */
export function Journey({ tier }: { tier: QualityTier }) {
  const root = useRef<HTMLDivElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const hero = useRef<HTMLDivElement>(null)
  const shade = useRef<HTMLDivElement>(null)
  const rail = useRef<HTMLDivElement>(null)
  const chapters = useRef<HTMLElement[]>([])
  const cards = useRef<HTMLElement[]>([])
  const confidence = useRef<HTMLSpanElement>(null)
  const area = useRef<HTMLSpanElement>(null)
  const volume = useRef<HTMLSpanElement>(null)
  const trigger = useRef<ScrollTrigger | null>(null)

  const rig = useMemo(createRig, [])
  const labels = useMemo(() => new LabelLayer(), [])
  const pointer = useMemo<PointerState>(() => ({ x: 0, y: 0, spin: 0, velocity: 0 }), [])
  const [ready, setReady] = useState(false)
  const onReady = useCallback(() => setReady(true), [])
  const active = useNearViewport(root, { margin: '10%' })

  useLayoutEffect(() => {
    const context = gsap.context(() => {
      const timeline = buildJourneyTimeline(rig, {
        stage: stage.current!,
        hero: hero.current!,
        shade: shade.current!,
        rail: rail.current!,
        chapters: chapters.current,
        cards: cards.current,
        readouts: { confidence: confidence.current!, area: area.current!, volume: volume.current! },
      })
      trigger.current = ScrollTrigger.create({
        animation: timeline,
        trigger: stage.current,
        start: 'top top',
        end: () => `+=${window.innerHeight * (window.innerWidth < 768 ? 6.5 : 8)}`,
        pin: true,
        scrub: 0.7,
        anticipatePin: 1,
        invalidateOnRefresh: false,
      })
    }, root)
    return () => {
      trigger.current = null
      context.revert()
    }
  }, [rig])

  // Drag the Earth with a mouse; touch keeps its normal job of scrolling.
  const drag = useRef<number | null>(null)
  const onPointerMove = (event: PointerEvent) => {
    if (event.pointerType !== 'mouse') return
    pointer.x = (event.clientX / window.innerWidth) * 2 - 1
    pointer.y = (event.clientY / window.innerHeight) * 2 - 1
    if (drag.current === null) return
    const dx = event.clientX - drag.current
    drag.current = event.clientX
    pointer.spin += dx * 0.004
    pointer.velocity = dx * 0.05
  }
  useEffect(() => {
    const release = () => { drag.current = null }
    window.addEventListener('pointerup', release)
    return () => window.removeEventListener('pointerup', release)
  }, [])

  const showPass = () => {
    const st = trigger.current
    if (st) scrollToPosition(st.start + (st.end - st.start) * PASS_START, 3.2)
  }

  return (
    <div ref={root} id="top">
      <section ref={stage} aria-label="Satellite intelligence" className="relative h-svh min-h-[34rem] overflow-hidden bg-ink" onPointerMove={onPointerMove}>
        <div
          className={`absolute inset-0 cursor-grab touch-pan-y transition-opacity duration-1000 active:cursor-grabbing ${ready ? 'opacity-100' : 'opacity-0'}`}
          onPointerDown={(event) => { if (event.pointerType === 'mouse') drag.current = event.clientX }}
        >
          <Suspense fallback={null}>
            <JourneyCanvas rig={rig} labels={labels} pointer={pointer} tier={tier} active={active} onReady={onReady} />
          </Suspense>
        </div>
        <div ref={shade} className="pointer-events-none absolute inset-0 bg-[linear-gradient(to_bottom,rgb(7_17_31/0.75)_30%,transparent_62%)] lg:bg-[linear-gradient(to_right,rgb(7_17_31/0.88)_8%,rgb(7_17_31/0.45)_40%,transparent_58%)]" />
        <div className="pointer-events-none absolute inset-0 bg-[linear-gradient(to_bottom,rgb(7_17_31/0.8),transparent_34%)] lg:bg-[radial-gradient(60%_62%_at_12%_100%,rgb(7_17_31/0.92),rgb(7_17_31/0.55)_45%,transparent)]" />
        <SceneLabels labels={labels} />

        <div ref={hero} className="pointer-events-none absolute inset-0">
          <div className="shell flex h-full items-start pt-[5.75rem] lg:items-center lg:pt-16">
            <HeroCopy onExplore={() => scrollToSection('platform')} onHow={showPass} />
          </div>
        </div>

        <div className="pointer-events-none absolute inset-0">
          <div className="shell relative h-full">
            {CHAPTERS.map((chapter, i) => (
              <div
                key={chapter.id}
                ref={(el) => { if (el) chapters.current[i] = el }}
                className="invisible absolute inset-x-[clamp(1.25rem,4vw,3rem)] top-20 max-w-[31rem] lg:bottom-20 lg:top-auto"
              >
                <h2 className="text-[clamp(1.75rem,3.6vw,3.25rem)] font-semibold leading-[1.05] tracking-[-0.035em] [text-shadow:0_2px_24px_rgb(7_17_31/0.9)]">{chapter.title}</h2>
                <p className="mt-3 text-[0.95rem] leading-relaxed text-[#c9d5e2] [text-shadow:0_1px_12px_rgb(7_17_31)] sm:text-lg">{chapter.body}</p>
              </div>
            ))}
            <div className="absolute inset-x-[clamp(1.25rem,4vw,3rem)] bottom-8 flex justify-end lg:bottom-auto lg:top-1/2 lg:-translate-y-1/2">
              <FindingCards
                readouts={{ confidence, area, volume }}
                setCard={(i) => (el) => { if (el) cards.current[i] = el }}
              />
            </div>
          </div>
        </div>

        <div className="absolute inset-x-0 bottom-0 h-[3px] bg-white/10" aria-hidden>
          <div ref={rail} className="h-full origin-left bg-teal" />
        </div>
      </section>
    </div>
  )
}
