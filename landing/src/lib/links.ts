/** Where "Discover KhanijDrishti" goes: the officer app, served next to this page. */
export const APP_URL: string = import.meta.env.VITE_APP_URL ?? '/app/'

export const NAV = [
  { id: 'platform', label: 'Platform' },
  { id: 'technology', label: 'Technology' },
  { id: 'solutions', label: 'Solutions' },
] as const
