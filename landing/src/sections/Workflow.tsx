import { BrainCircuit, ClipboardCheck, MapPinned, Satellite, UserRoundCheck, type LucideIcon } from 'lucide-react'
import { useLayoutEffect, useRef } from 'react'
import { usePrefersReducedMotion } from '../hooks/useMediaQuery'
import { gsap } from '../lib/scroll'
import { RevealLines } from '../ui/Reveal'

const STAGES: Array<{ icon: LucideIcon; title: string; points: string[] }> = [
  { icon: Satellite, title: 'Satellite Imagery', points: ['High-resolution satellite data', 'Periodic monitoring of designated regions'] },
  { icon: BrainCircuit, title: 'AI Analysis', points: ['Image processing', 'Change detection', 'Excavation and encroachment identification'] },
  { icon: MapPinned, title: 'Geospatial Correlation', points: ['Lease boundary mapping', 'Permit validation', 'e-Transit Pass correlation'] },
  { icon: UserRoundCheck, title: 'Officer Review', points: ['AI detection review', 'Risk prioritization', 'Case creation'] },
  { icon: ClipboardCheck, title: 'Field Verification', points: ['Flying Squad assignment', 'GPS-tagged evidence', 'Field inspection reports'] },
]

/** Five stages on one line that draws itself with the scroll. */
export function Workflow() {
  const root = useRef<HTMLElement>(null)
  const reducedMotion = usePrefersReducedMotion()

  useLayoutEffect(() => {
    if (reducedMotion) return
    const context = gsap.context(() => {
      const wide = window.matchMedia('(min-width: 1024px)').matches
      const tl = gsap.timeline({
        defaults: { ease: 'none' },
        scrollTrigger: { trigger: '[data-track]', start: wide ? 'top 82%' : 'top 72%', end: wide ? 'top 28%' : 'bottom 55%', scrub: 0.6 },
      })
      const axis = wide ? 'scaleX' : 'scaleY'
      tl.fromTo('[data-line]', { [axis]: 0 }, { [axis]: 1, duration: 5 }, 0)
      gsap.utils.toArray<HTMLElement>('[data-stage]').forEach((stage, i) => {
        const at = (i / STAGES.length) * 5
        tl.fromTo(stage.querySelector('[data-node]'), { backgroundColor: '#0b1929', color: '#64748b', borderColor: '#29435b' }, { backgroundColor: '#00d6b2', color: '#07111f', borderColor: '#00d6b2', duration: 0.4 }, at)
        tl.fromTo(stage.querySelector('[data-copy]'), { opacity: 0.28, y: 18 }, { opacity: 1, y: 0, duration: 0.7 }, at)
      })
    }, root)
    return () => context.revert()
  }, [reducedMotion])

  return (
    <section ref={root} id="technology" tabIndex={-1} aria-labelledby="workflow-title" className="border-y border-white/8 bg-ink-2 py-24 lg:py-36">
      <div className="shell">
        <RevealLines id="workflow-title" lines={['From Satellite', 'to Intelligence']} className="display" />
        <div data-track className="relative mt-14 lg:mt-24">
          <div className="absolute bottom-0 left-7 top-0 w-px bg-white/12 lg:bottom-auto lg:left-0 lg:right-0 lg:top-7 lg:h-px lg:w-auto" aria-hidden>
            <div data-line className="size-full origin-top bg-teal shadow-[0_0_14px_var(--color-teal)] lg:origin-left" />
          </div>
          <ol className="relative grid gap-11 lg:grid-cols-5 lg:gap-7">
            {STAGES.map(({ icon: Icon, title, points }) => (
              <li key={title} data-stage className="flex gap-6 lg:block">
                <span data-node className="grid size-14 shrink-0 place-items-center rounded-xl border border-teal bg-teal text-ink">
                  <Icon size={24} strokeWidth={1.8} aria-hidden />
                </span>
                <div data-copy className="lg:mt-8">
                  <h3 className="text-xl font-semibold tracking-[-0.02em]">{title}</h3>
                  <ul className="mt-3 space-y-1.5 text-[0.95rem] leading-snug text-muted">
                    {points.map((point) => <li key={point}>{point}</li>)}
                  </ul>
                </div>
              </li>
            ))}
          </ol>
        </div>
      </div>
    </section>
  )
}
