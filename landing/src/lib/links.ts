/** Where "Discover KhanijDrishti" goes: the officer app. Override per deployment. */
export const APP_URL: string = import.meta.env.VITE_APP_URL ?? 'http://localhost:8080'

export const NAV = [
  { id: 'platform', label: 'Platform' },
  { id: 'technology', label: 'Technology' },
  { id: 'solutions', label: 'Solutions' },
] as const
