import { MotionConfig } from 'motion/react'
import { useEffect } from 'react'
import { usePrefersReducedMotion } from './hooks/useMediaQuery'
import { Journey } from './journey/Journey'
import { StaticJourney } from './journey/StaticJourney'
import { getCapability } from './lib/capability'
import { ScrollTrigger, startSmoothScroll } from './lib/scroll'
import { Challenge } from './sections/Challenge'
import { Dashboard } from './sections/Dashboard'
import { Field } from './sections/Field'
import { FinalCta } from './sections/FinalCta'
import { Footer } from './sections/Footer'
import { Header } from './sections/Header'
import { Workflow } from './sections/Workflow'
import { DigitalTwin } from './twin/DigitalTwin'

export default function App() {
  const { webgl, tier } = getCapability()
  const reducedMotion = usePrefersReducedMotion()
  const cinematic = webgl && !reducedMotion

  useEffect(() => (reducedMotion ? undefined : startSmoothScroll()), [reducedMotion])
  useEffect(() => {
    // Font swap changes section heights, which moves every trigger below it.
    let live = true
    void document.fonts.ready.then(() => { if (live) ScrollTrigger.refresh() })
    return () => { live = false }
  }, [cinematic])

  return (
    <MotionConfig reducedMotion="user">
      <Header />
      <main>
        {cinematic ? <Journey tier={tier} /> : <StaticJourney />}
        <Challenge />
        <Workflow />
        <DigitalTwin />
        <Dashboard />
        <Field />
        <FinalCta />
      </main>
      <Footer />
    </MotionConfig>
  )
}
