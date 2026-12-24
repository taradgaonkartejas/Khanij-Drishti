import { useEffect, useState, type RefObject } from 'react'

interface Options {
  /** Distance outside the viewport that still counts as near. */
  margin?: string
  /** Stay true after the first hit. */
  once?: boolean
}

export function useNearViewport(ref: RefObject<HTMLElement | null>, { margin = '0px', once = false }: Options = {}): boolean {
  const [near, setNear] = useState(false)
  useEffect(() => {
    const element = ref.current
    if (!element) return
    const observer = new IntersectionObserver(
      ([entry]) => {
        setNear(entry.isIntersecting)
        if (entry.isIntersecting && once) observer.disconnect()
      },
      { rootMargin: margin },
    )
    observer.observe(element)
    return () => observer.disconnect()
  }, [ref, margin, once])
  return near
}
