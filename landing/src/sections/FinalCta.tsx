import { ArrowUpRight } from 'lucide-react'
import { lazy, Suspense, useRef } from 'react'
import { usePrefersReducedMotion } from '../hooks/useMediaQuery'
import { useNearViewport } from '../hooks/useNearViewport'
import { getCapability } from '../lib/capability'
import { APP_URL } from '../lib/links'
import { ButtonLink } from '../ui/Button'
import { Reveal, RevealLines } from '../ui/Reveal'

const HorizonCanvas = lazy(() => import('./HorizonCanvas'))

export function FinalCta() {
  const section = useRef<HTMLElement>(null)
  const { webgl, tier } = getCapability()
  const reducedMotion = usePrefersReducedMotion()
  const mount = useNearViewport(section, { margin: '700px', once: true })
  const active = useNearViewport(section)
  return (
    <section ref={section} aria-labelledby="cta-title" className="relative isolate flex min-h-svh items-start overflow-hidden bg-ink">
      <div className="absolute inset-0 -z-10" aria-hidden>
        {webgl && mount && (
          <Suspense fallback={null}>
            <HorizonCanvas active={active} tier={tier} still={reducedMotion} trigger={section} />
          </Suspense>
        )}
        {!webgl && <div className="size-full bg-[radial-gradient(90%_60%_at_50%_100%,#10405a,transparent_70%)]" />}
        <div className="absolute inset-0 bg-[linear-gradient(to_bottom,var(--color-ink)_4%,rgb(7_17_31/0.35)_48%,transparent_70%,var(--color-ink)_100%)]" />
      </div>
      <div className="shell py-32 text-center lg:py-40">
        <RevealLines id="cta-title" lines={['Every change matters.', 'Every location counts.']} className="text-[clamp(2.5rem,7vw,6.5rem)] font-semibold leading-[0.98] tracking-[-0.045em]" />
        <Reveal delay={0.2}>
          <p className="lede mx-auto mt-7 max-w-xl !text-[#b4c2d3]">Bring satellite intelligence, AI detection, and field verification together in one unified mining monitoring platform.</p>
          <ButtonLink href={APP_URL} className="mt-9">
            Discover KhanijDrishti
            <ArrowUpRight size={18} className="transition-transform duration-200 group-hover:-translate-y-0.5 group-hover:translate-x-0.5" />
          </ButtonLink>
        </Reveal>
      </div>
    </section>
  )
}
