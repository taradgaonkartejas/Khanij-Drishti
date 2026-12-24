import { gsap } from '../lib/scroll'
import { FINDING } from './content'
import type { Rig } from './rig'

interface Elements {
  stage: HTMLElement
  hero: HTMLElement
  shade: HTMLElement
  chapters: HTMLElement[]
  cards: HTMLElement[]
  rail: HTMLElement
  readouts: { confidence: HTMLElement; area: HTMLElement; volume: HTMLElement }
}

/** Progress marks, 0-100, where each chapter's caption is on screen. */
const CHAPTER_WINDOWS: ReadonlyArray<readonly [number, number]> = [
  [10, 20],
  [28, 36],
  [39, 57],
  [60, 72],
  [77, 100],
]
/** Point in the journey used by "See How It Works". */
export const PASS_START = 0.31

/**
 * The whole pinned story on one 100-unit timeline. ScrollTrigger scrubs it, so
 * satellite, camera, beam, terrain and overlays are all functions of scroll.
 */
export function buildJourneyTimeline(rig: Rig, el: Elements): gsap.core.Timeline {
  const tl = gsap.timeline({ defaults: { ease: 'none' } })
  const set = (at: number, duration: number, to: Partial<Rig>, ease = 'none') => tl.to(rig, { ...to, duration, ease }, at)

  // Hero leaves, Earth moves to centre and fills the view.
  tl.to(el.hero, { autoAlpha: 0, y: -70, duration: 7, ease: 'power1.in' }, 0)
  tl.to(el.shade, { autoAlpha: 0, duration: 7 }, 1)
  set(1, 12, { offset: 0 }, 'power2.inOut')
  set(3, 21, { approach: 1 }, 'power2.inOut')
  set(13, 4, { globeLabels: 0 })

  // Through the cloud layer, down to the untouched landscape.
  set(17, 6.4, { veil: 1 }, 'power1.in')
  set(23.6, 0.01, { ground: 1 })
  set(24, 6.5, { veil: 0 }, 'power1.out')
  set(23.7, 13, { camX: -15, camY: 22, camZ: 45, lookX: -8, lookY: 2.6, lookZ: -3 }, 'power2.out')

  // The pass: one linear sweep, so the satellite tracks the scrollbar.
  set(33, 33, { scanX: 58 })
  set(35, 3, { beam: 1 })
  set(61, 4, { beam: 0 })
  set(37, 24, { camX: 13, camY: 20, camZ: 43, lookX: 7, lookZ: -4 }, 'sine.inOut')
  set(40, 12, { grid: 1, coordinates: 1 })
  set(41, 6, { detect: 1, sand: 1, markers: 1 })
  set(45, 6, { drawWest: 1 }, 'power1.inOut')
  set(49, 6, { drawSandWest: 1 }, 'power1.inOut')
  set(53, 6, { drawMain: 1 }, 'power1.inOut')
  set(56, 6, { drawExcursion: 1 }, 'power1.inOut')
  set(59, 6, { drawSandEast: 1 }, 'power1.inOut')

  // Hold wide, draw the registered lease, then move in on the breach.
  set(62, 5, { camX: 5, camY: 28, camZ: 42, lookX: 3, lookY: 0, lookZ: -2 }, 'sine.inOut')
  set(65, 9, { lease: 1 }, 'power1.inOut')
  set(65, 2, { leaseOpacity: 1 })
  set(70, 11, { camX: 21, camY: 11, camZ: 11, lookX: 17, lookY: 0, lookZ: -7.5, focus: 1, grid: 0.55, contour: 0.7 }, 'power2.inOut')
  set(81, 19, { camX: 12, camY: 10, camZ: 13.5, lookX: 16.4 }, 'sine.out')

  CHAPTER_WINDOWS.forEach(([from, to], i) => {
    const node = el.chapters[i]
    tl.fromTo(node, { autoAlpha: 0, y: 34 }, { autoAlpha: 1, y: 0, duration: 2.4, ease: 'power2.out' }, from)
    if (to < 100) tl.to(node, { autoAlpha: 0, y: -26, duration: 2, ease: 'power1.in' }, to)
  })

  el.cards.forEach((card, i) => {
    tl.fromTo(card, { autoAlpha: 0, y: 40, scale: 0.96 }, { autoAlpha: 1, y: 0, scale: 1, duration: 2.6, ease: 'power3.out' }, 78 + i * 2.5)
  })
  const count = { confidence: 0, area: 0, volume: 0 }
  tl.to(
    count,
    {
      confidence: FINDING.confidence,
      area: FINDING.areaHectares,
      volume: FINDING.volumeCubicMetres,
      duration: 10,
      ease: 'power1.out',
      onUpdate: () => {
        el.readouts.confidence.textContent = count.confidence.toFixed(1)
        el.readouts.area.textContent = count.area.toFixed(1)
        el.readouts.volume.textContent = Math.round(count.volume).toLocaleString('en-IN')
      },
    },
    80,
  )

  tl.fromTo(el.rail, { scaleX: 0 }, { scaleX: 1, duration: 100 }, 0)
  return tl
}
