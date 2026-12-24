import { motion, useReducedMotion } from 'motion/react'
import type { ReactNode } from 'react'

const EASE = [0.16, 1, 0.3, 1] as const

/** Lines of a heading rising into place one after another. */
export function RevealLines({ lines, as = 'h2', className = '', id }: { lines: string[]; as?: 'h2' | 'h3'; className?: string; id?: string }) {
  const Tag = as
  const reduce = useReducedMotion()
  return (
    <Tag id={id} className={className}>
      <motion.span className="block" initial="hidden" whileInView="shown" viewport={{ once: true, margin: '-12%' }} transition={{ staggerChildren: 0.12 }}>
        {lines.map((line) => (
          <span key={line} className="-mb-[0.14em] block overflow-hidden pb-[0.14em]">
            <motion.span
              className="block"
              variants={{ hidden: { y: reduce ? 0 : '105%', opacity: 0 }, shown: { y: 0, opacity: 1, transition: { duration: 0.95, ease: EASE } } }}
            >
              {line}{' '}
            </motion.span>
          </span>
        ))}
      </motion.span>
    </Tag>
  )
}

export function Reveal({ children, delay = 0, className = '' }: { children: ReactNode; delay?: number; className?: string }) {
  const reduce = useReducedMotion()
  return (
    <motion.div
      className={className}
      initial={{ opacity: 0, y: reduce ? 0 : 26 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: '-10%' }}
      transition={{ duration: 0.8, delay, ease: EASE }}
    >
      {children}
    </motion.div>
  )
}
