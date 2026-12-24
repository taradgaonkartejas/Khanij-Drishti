export function Logo({ className = '' }: { className?: string }) {
  return (
    <span className={`inline-flex items-center gap-2.5 ${className}`}>
      <svg viewBox="0 0 32 24" className="h-6 w-8" fill="none" aria-hidden>
        <path d="M2 12C6.500 5 11 2 16 2s9.500 3 14 10c-4.500 7-9 10-14 10S6.500 19 2 12Z" stroke="#00D6B2" strokeWidth="1.8" />
        <path d="m16 5.500 5.200 6.500-5.200 6.500-5.200-6.500L16 5.500Z" fill="#00D6B2" />
        <path d="M10.800 12h10.400L16 18.500 10.800 12Z" fill="#07111F" fillOpacity=".38" />
      </svg>
      <span className="text-[1.05rem] font-semibold tracking-[-0.02em]">
        Khanij<span className="text-teal">Drishti</span>
      </span>
    </span>
  )
}
