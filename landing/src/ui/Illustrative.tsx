/** Marks sample figures. The prototype runs largely on simulated records. */
export function Illustrative({ children = 'Illustrative data', className = '' }: { children?: string; className?: string }) {
  return <span className={`text-xs text-muted ${className}`}>{children}</span>
}
