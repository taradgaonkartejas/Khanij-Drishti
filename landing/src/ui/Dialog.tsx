import { X } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useId, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { setScrollLocked } from '../lib/scroll'

interface Props {
  open: boolean
  title: string
  onClose: () => void
  children: ReactNode
}

export function Dialog({ open, title, onClose, children }: Props) {
  return createPortal(<AnimatePresence>{open && <Panel title={title} onClose={onClose}>{children}</Panel>}</AnimatePresence>, document.body)
}

function Panel({ title, onClose, children }: Omit<Props, 'open'>) {
  const close = useRef<HTMLButtonElement>(null)
  const titleId = useId()
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    const root = document.getElementById('root')
    // `inert` keeps focus and screen readers inside the dialog.
    root?.setAttribute('inert', '')
    setScrollLocked(true)
    close.current?.focus()
    const onKey = (event: KeyboardEvent) => event.key === 'Escape' && onCloseRef.current()
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('keydown', onKey)
      root?.removeAttribute('inert')
      setScrollLocked(false)
      previous?.focus({ preventScroll: true })
    }
  }, [])

  return (
    <motion.div
      className="fixed inset-0 z-[80] grid place-items-center bg-ink/75 p-5 backdrop-blur-sm"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      onClick={(event) => event.target === event.currentTarget && onClose()}
    >
      <motion.div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="relative w-full max-w-lg rounded-xl border border-white/15 bg-ink-2 p-7 shadow-2xl"
        initial={{ y: 28, scale: 0.97 }}
        animate={{ y: 0, scale: 1 }}
        exit={{ y: 16, scale: 0.98 }}
        transition={{ type: 'spring', stiffness: 320, damping: 30 }}
      >
        <h2 id={titleId} className="pr-10 text-xl font-semibold tracking-tight">{title}</h2>
        <button ref={close} type="button" onClick={onClose} aria-label="Close" className="absolute right-4 top-4 grid size-11 cursor-pointer place-items-center rounded-lg text-muted hover:bg-surface hover:text-text">
          <X size={20} />
        </button>
        <div className="mt-4 space-y-3 leading-relaxed text-muted">{children}</div>
      </motion.div>
    </motion.div>
  )
}
