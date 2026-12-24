import gsap from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import Lenis from 'lenis'

gsap.registerPlugin(ScrollTrigger)
// Mobile browsers resize the viewport when the URL bar hides; do not re-pin for that.
ScrollTrigger.config({ ignoreMobileResize: true })

let lenis: Lenis | null = null

/** Starts smooth scrolling and drives it from GSAP's single ticker. */
export function startSmoothScroll(): () => void {
  const instance = new Lenis({ lerp: 0.11, wheelMultiplier: 0.9 })
  lenis = instance
  const tick = (time: number) => instance.raf(time * 1000)
  instance.on('scroll', ScrollTrigger.update)
  gsap.ticker.add(tick)
  gsap.ticker.lagSmoothing(0)
  return () => {
    gsap.ticker.remove(tick)
    instance.destroy()
    if (lenis === instance) lenis = null
  }
}

export function setScrollLocked(locked: boolean): void {
  if (locked) lenis?.stop()
  else lenis?.start()
  document.documentElement.style.overflow = locked ? 'hidden' : ''
}

export function scrollToPosition(target: number | HTMLElement, duration = 1.6): void {
  if (lenis) {
    lenis.scrollTo(target, { duration, force: true })
    return
  }
  const top = typeof target === 'number' ? target : target.getBoundingClientRect().top + window.scrollY
  window.scrollTo({ top })
}

export function scrollToSection(id: string): void {
  const element = document.getElementById(id)
  if (!element) return
  scrollToPosition(element)
  // Keep keyboard users in step with the viewport.
  element.focus({ preventScroll: true })
}

export { gsap, ScrollTrigger }
