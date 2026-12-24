import { motion, type HTMLMotionProps } from 'motion/react'

type Variant = 'primary' | 'secondary'

const STYLES: Record<Variant, string> = {
  primary: 'bg-teal text-ink hover:bg-[#2be9c8]',
  secondary: 'border border-white/20 bg-ink/40 text-text hover:border-teal/70 hover:bg-surface/70',
}
const BASE =
  'group inline-flex min-h-12 cursor-pointer items-center justify-center gap-2.5 rounded-lg px-6 py-3 text-[0.95rem] font-semibold transition-colors duration-200'
const spring = { type: 'spring', stiffness: 420, damping: 26 } as const

export function Button({ variant = 'primary', className = '', ...props }: HTMLMotionProps<'button'> & { variant?: Variant }) {
  return <motion.button type="button" whileHover={{ y: -2 }} whileTap={{ scale: 0.97 }} transition={spring} className={`${BASE} ${STYLES[variant]} ${className}`} {...props} />
}

export function ButtonLink({ variant = 'primary', className = '', ...props }: HTMLMotionProps<'a'> & { variant?: Variant }) {
  return <motion.a whileHover={{ y: -2 }} whileTap={{ scale: 0.97 }} transition={spring} className={`${BASE} ${STYLES[variant]} ${className}`} {...props} />
}
