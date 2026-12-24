import { animate, useInView, useReducedMotion } from 'motion/react'
import { useEffect, useRef } from 'react'

const format = (value: number, decimals: number) =>
  value.toLocaleString('en-IN', { minimumFractionDigits: decimals, maximumFractionDigits: decimals })

/** Counts to `value` once seen, then eases between later values. */
export function CountUp({ value, decimals = 0 }: { value: number; decimals?: number }) {
  const ref = useRef<HTMLSpanElement>(null)
  const shown = useRef(0)
  const inView = useInView(ref, { once: true, margin: '-5%' })
  const reduce = useReducedMotion()
  useEffect(() => {
    if (!inView) return
    const write = (v: number) => {
      shown.current = v
      if (ref.current) ref.current.textContent = format(v, decimals)
    }
    if (reduce) {
      write(value)
      return
    }
    const controls = animate(shown.current, value, { duration: 1.1, ease: [0.16, 1, 0.3, 1], onUpdate: write })
    return () => controls.stop()
  }, [inView, value, decimals, reduce])
  return (
    <>
      <span ref={ref} aria-hidden>{format(0, decimals)}</span>
      <span className="sr-only">{format(value, decimals)}</span>
    </>
  )
}
