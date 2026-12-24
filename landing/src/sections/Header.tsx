import { Menu, X } from 'lucide-react'
import { AnimatePresence, motion, useMotionValueEvent, useScroll } from 'motion/react'
import { useState } from 'react'
import { NAV } from '../lib/links'
import { scrollToPosition, scrollToSection } from '../lib/scroll'
import { Logo } from '../ui/Logo'

export function Header() {
  const { scrollY } = useScroll()
  const [scrolled, setScrolled] = useState(false)
  const [open, setOpen] = useState(false)
  useMotionValueEvent(scrollY, 'change', (y) => setScrolled(y > 40))
  const go = (id: string) => {
    setOpen(false)
    scrollToSection(id)
  }
  return (
    <header className="fixed inset-x-0 top-0 z-50">
      <a
        href="#challenge"
        onClick={(event) => { event.preventDefault(); go('challenge') }}
        className="absolute left-4 top-3 z-10 -translate-y-20 rounded-md bg-teal px-4 py-2 font-semibold text-ink focus:translate-y-0"
      >
        Skip the animated tour
      </a>
      <div className={`border-b transition-colors duration-300 ${scrolled || open ? 'border-white/10 bg-ink/85 backdrop-blur-md' : 'border-transparent'}`}>
        <div className="shell flex h-16 items-center justify-between">
          <a href="#top" onClick={(event) => { event.preventDefault(); setOpen(false); scrollToPosition(0) }} aria-label="KhanijDrishti, back to top"><Logo /></a>
          <nav aria-label="Main" className="hidden gap-1 md:flex">
            {NAV.map(({ id, label }) => (
              <a key={id} href={`#${id}`} onClick={(event) => { event.preventDefault(); go(id) }} className="flex min-h-11 items-center rounded-md px-4 text-[0.95rem] font-medium text-[#cbd7e4] transition-colors hover:text-teal">
                {label}
              </a>
            ))}
          </nav>
          <button type="button" aria-label={open ? 'Close menu' : 'Open menu'} aria-expanded={open} aria-controls="mobile-menu" onClick={() => setOpen(!open)} className="-mr-2.5 grid size-11 cursor-pointer place-items-center md:hidden">
            {open ? <X size={22} /> : <Menu size={22} />}
          </button>
        </div>
      </div>
      <AnimatePresence>
        {open && (
          <motion.nav
            id="mobile-menu"
            aria-label="Mobile"
            className="overflow-hidden border-b border-white/10 bg-ink/95 backdrop-blur-md md:hidden"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.28, ease: [0.16, 1, 0.3, 1] }}
          >
            <div className="shell pb-5 pt-2">
              {NAV.map(({ id, label }) => (
                <a key={id} href={`#${id}`} onClick={(event) => { event.preventDefault(); go(id) }} className="flex min-h-14 items-center border-b border-white/10 text-xl font-semibold last:border-0">{label}</a>
              ))}
            </div>
          </motion.nav>
        )}
      </AnimatePresence>
    </header>
  )
}
