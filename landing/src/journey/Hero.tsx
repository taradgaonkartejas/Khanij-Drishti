import { ArrowDown, ArrowRight } from 'lucide-react'
import { motion, useReducedMotion } from 'motion/react'
import { Button } from '../ui/Button'
import { HERO } from './content'

const EASE = [0.16, 1, 0.3, 1] as const

export function HeroCopy({ onExplore, onHow }: { onExplore: () => void; onHow: () => void }) {
  const reduce = useReducedMotion()
  const rise = (delay: number) => ({
    initial: { opacity: 0, y: reduce ? 0 : 24 },
    animate: { opacity: 1, y: 0 },
    transition: { duration: 0.9, delay, ease: EASE },
  })
  return (
    <div className="pointer-events-auto max-w-[46rem]">
      <motion.p {...rise(0.1)} className="inline-flex items-center gap-2 rounded-md border border-teal/35 bg-ink/60 px-3 py-1.5 text-[0.7rem] font-semibold tracking-[0.08em] text-teal">
        {HERO.badge}
      </motion.p>
      <h1 className="mt-5 text-[clamp(2.3rem,4.15vw,4.25rem)] font-semibold leading-[1.02] tracking-[-0.042em] sm:mt-7">
        {HERO.headline.map((line, i) => (
          <span key={line} className="-mb-[0.12em] block overflow-hidden pb-[0.12em]">
            <motion.span
              className="block lg:whitespace-nowrap"
              initial={{ y: reduce ? 0 : '105%' }}
              animate={{ y: 0 }}
              transition={{ duration: 1.1, delay: 0.2 + i * 0.13, ease: EASE }}
            >
              {line}{' '}
            </motion.span>
          </span>
        ))}
      </h1>
      <motion.p {...rise(0.55)} className="mt-5 max-w-[33rem] text-[0.95rem] leading-relaxed text-[#b4c2d3] sm:mt-6 sm:text-[1.05rem]">
        {HERO.body}
      </motion.p>
      <motion.div {...rise(0.7)} className="mt-6 flex flex-wrap gap-3 sm:mt-9">
        <Button onClick={onExplore}>
          Explore the Platform
          <ArrowRight size={18} className="transition-transform duration-200 group-hover:translate-x-1" />
        </Button>
        <Button variant="secondary" onClick={onHow}>
          See How It Works
          <ArrowDown size={18} className="transition-transform duration-200 group-hover:translate-y-0.5" />
        </Button>
      </motion.div>
    </div>
  )
}
