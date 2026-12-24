import { scrollToSection } from '../lib/scroll'
import { LATEST, NATURAL, type Extent } from '../terrain/field'
import { Illustrative } from '../ui/Illustrative'
import { SiteMap } from '../ui/SiteMap'
import { StaticGlobe } from '../ui/StaticGlobe'
import { CHAPTERS, FINDING } from './content'
import { HeroCopy } from './Hero'

const WIDE: Extent = { minX: -32, maxX: 34, minZ: -21, maxZ: 21 }
const CLOSE: Extent = { minX: -2, maxX: 26, minZ: -18, maxZ: 0 }

const FIGURES = [
  ['Confidence', `${FINDING.confidence}%`],
  ['Excavation Area', `${FINDING.areaHectares} Hectares`],
  ['Estimated Volume Change', `${FINDING.volumeCubicMetres.toLocaleString('en-IN')} m³`],
]

/** The same story as stills, for reduced motion and browsers without WebGL. */
export function StaticJourney() {
  const [, before, pass, change, evidence] = CHAPTERS
  const steps = [
    { ...before, map: <SiteMap extent={WIDE} state={NATURAL} label="Map of the site before mining: a river, forest and fields" className="aspect-[11/7] rounded-xl" /> },
    { ...pass, map: <SiteMap extent={WIDE} state={LATEST} label="Map of the same site after mining: three pits, a haul road and wider sand bars" className="aspect-[11/7] rounded-xl" /> },
    { ...change, map: <SiteMap extent={WIDE} state={LATEST} detections={['westPit', 'mainPit', 'excursion', 'sandWest', 'sandEast']} label="The same map with three excavation areas and two sand encroachment areas outlined" className="aspect-[11/7] rounded-xl" /> },
    { ...evidence, map: <SiteMap extent={CLOSE} state={LATEST} detections={['mainPit', 'excursion']} lease label="Close view: one excavation lies outside the registered lease boundary" className="aspect-[11/7] rounded-xl" /> },
  ]
  return (
    <div id="top">
      <section aria-label="Satellite intelligence" className="overflow-hidden">
        <div className="shell grid min-h-svh items-center gap-14 pb-20 pt-28 lg:grid-cols-[1.1fr_1fr]">
          <HeroCopy onExplore={() => scrollToSection('platform')} onHow={() => scrollToSection('story')} />
          <StaticGlobe className="mx-auto w-[min(84%,32rem)]" />
        </div>
      </section>
      <section id="story" tabIndex={-1} aria-label="How a pass becomes a finding" className="shell space-y-20 py-20 lg:space-y-28">
        {steps.map((step, i) => (
          <div key={step.id} className="grid items-center gap-7 lg:grid-cols-12 lg:gap-12">
            <div className={`lg:col-span-7 ${i % 2 ? 'lg:order-2' : ''}`}>{step.map}</div>
            <div className="lg:col-span-5">
              <h2 className="text-3xl font-semibold tracking-[-0.03em] lg:text-5xl">{step.title}</h2>
              <p className="lede mt-4">{step.body}</p>
              {step.id === 'evidence' && (
                <div className="mt-7 border-t border-white/15 pt-5">
                  <p className="font-semibold">AI Detection Identified</p>
                  <dl className="mt-3 space-y-2">
                    {FIGURES.map(([name, value]) => (
                      <div key={name} className="flex justify-between gap-4">
                        <dt className="text-muted">{name}</dt>
                        <dd className="data font-semibold">{value}</dd>
                      </div>
                    ))}
                  </dl>
                  <p className="mt-3 font-semibold text-[#ffb3a3]">Boundary Deviation Detected</p>
                  <Illustrative className="mt-3 block">Illustrative figures</Illustrative>
                </div>
              )}
            </div>
          </div>
        ))}
      </section>
    </div>
  )
}
