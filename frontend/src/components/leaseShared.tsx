import { AlertTriangle, CheckCircle2, CircleDot, Clock3, Leaf, Scale, Truck, XCircle } from 'lucide-react';
import type { ReactNode } from 'react';
import { useI18n } from '../i18n';

export const ha = (m2: number | null | undefined) => m2 == null ? '–' : (m2 / 10000).toLocaleString('en-IN', { maximumFractionDigits: 1 });

type FlagKey = 'outside_boundary_candidate' | 'inside_lease_activity' | 'activity_after_lease_expiry' | 'no_change' | 'no_satellite_pass';
const FLAG_ICON: Record<FlagKey, ReactNode> = {
  outside_boundary_candidate: <AlertTriangle size={13} />, inside_lease_activity: <CircleDot size={13} />,
  activity_after_lease_expiry: <Clock3 size={13} />, no_change: <CheckCircle2 size={13} />, no_satellite_pass: <Leaf size={13} />,
};
const FLAG_TONE: Record<FlagKey, string> = {
  outside_boundary_candidate: 'critical', inside_lease_activity: 'info', activity_after_lease_expiry: 'critical',
  no_change: 'ok', no_satellite_pass: 'neutral',
};

/** A flag is always an icon plus words, never colour alone. */
export function FlagChip({ flag }: { flag: string }) {
  const { t } = useI18n();
  const key = flag as FlagKey;
  return <span className={`flag-chip ${FLAG_TONE[key] ?? 'neutral'}`}>{FLAG_ICON[key] ?? (flag === 'vehicles_seen' ? <Truck size={13} /> : <Scale size={13} />)}
    {t(`flag_${flag}` as never) || flag.replace(/_/g, ' ')}</span>;
}

export function ReviewState({ status }: { status: string }) {
  const { t } = useI18n();
  const icon = status === 'accepted' ? <CheckCircle2 size={13} /> : status === 'rejected' ? <XCircle size={13} /> : <Clock3 size={13} />;
  return <span className={`review-state ${status}`}>{icon}{t(`review_${status}` as never) || status}</span>;
}

export function RiskBadge({ score, level }: { score: number; level: string }) {
  const { t } = useI18n();
  return <span className={`risk-badge ${level}`} title={t('risk_score')}><strong>{Math.round(score)}</strong>{t(`risk_${level}` as never)}</span>;
}

export function SimTag() {
  const { t } = useI18n();
  return <em className="tag sim">{t('simulated')}</em>;
}

/** "Simulated" for demo leases; "Real lease · <boundary quality>" for leases from published documents. */
export function LeaseTag({ simulated, quality }: { simulated?: boolean; quality?: string | null }) {
  const { t } = useI18n();
  if (simulated !== false) return <SimTag />;
  return <em className="tag real" title={t('real_lease_tag_hint')}>{t('real_lease_tag')}{quality ? ` · ${t(`quality_${quality}` as never)}` : ''}</em>;
}

export type Source = 'all' | 'real' | 'sim';
export const matchesSource = (source: Source, simulated: boolean | undefined) =>
  source === 'all' || (source === 'real' ? simulated === false : simulated !== false);

/** All / Real / Simulated switch for lists of leases and alerts. */
export function SourceFilter({ value, onChange }: { value: Source; onChange: (s: Source) => void }) {
  const { t } = useI18n();
  return <div className="seg" role="tablist" aria-label={t('source_filter')}>
    {(['all', 'real', 'sim'] as const).map((k) => <button key={k} type="button" role="tab" aria-selected={value === k}
      className={value === k ? 'on' : ''} onClick={() => onChange(k)}>{t(`source_${k}` as never)}</button>)}
  </div>;
}

/** Lease validity for display: real leases may have none in their public documents. */
export function validity(from: string | null | undefined, to: string | null | undefined, label: string, unknown: string) {
  return from || to ? `${label} ${from ?? '?'} → ${to ?? '?'}` : unknown;
}

/** Sentinel-2 mineral screening indices (ai/mineral_indices.py): layer kind s2_min_<key>, one sequential ramp. */
export type MineralIndex = 'ironoxide' | 'ferrous' | 'clay' | 'darkore';
export const MINERALS: MineralIndex[] = ['ironoxide', 'ferrous', 'clay', 'darkore'];
export const MINERAL_RAMP = 'linear-gradient(90deg, #ffeda0, #feb24c, #f03b20, #a50f15)';
