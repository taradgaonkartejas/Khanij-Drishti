import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, Download, ExternalLink, FileText, FolderOpen, Gavel, Gauge, IndianRupee, ScanSearch, X } from 'lucide-react';
import type { Feature, FeatureCollection, MultiPolygon, Polygon, Position } from 'geojson';
import { caseApi, leaseApi, reportUrl, type CaseListItem, type HaltRec, type LeaseProps, type LeaseRisk } from '../api';
import { fmtCrore } from '../format';
import { useI18n } from '../i18n';
import { GeoCanvas, GeoPath, ScaleBar, boundsOf, useProj } from './GeoCanvas';
import { RiskBadge, SimTag } from './leaseShared';

type LeaseFeature = Feature<Polygon | MultiPolygon, LeaseProps>;
const DISTRICTS = ['Chandrapur', 'Gadchiroli', 'Nagpur', 'Dhanbad', 'Udaipur'];

function centroid(g: Polygon | MultiPolygon): Position {
  const ring = g.type === 'Polygon' ? g.coordinates[0] : g.coordinates[0][0];
  const n = ring.length - 1 || 1;
  return [ring.slice(0, n).reduce((a, c) => a + c[0], 0) / n, ring.slice(0, n).reduce((a, c) => a + c[1], 0) / n];
}

/** Lease label: rank number and score in words beside the shape, so risk never relies on fill colour. */
function LeaseLabel({ f, risk, selected, u }: { f: LeaseFeature; risk?: LeaseRisk; selected: boolean; u: number }) {
  const p = useProj();
  const [lon, lat] = centroid(f.geometry);
  const x = p.x(lon), y = p.y(lat);
  const label = `${f.properties.lease_id.split('-').pop()} · ${risk ? Math.round(risk.score) : '–'}`;
  const high = risk?.level === 'high';
  const w = label.length * 6.6 + (high ? 26 : 14);
  // u = viewBox units per screen pixel, so the label stays ~11px on screen whatever the map scale.
  return <g className={`lease-label ${risk?.level ?? 'low'} ${selected ? 'selected' : ''}`}
    transform={`translate(${x},${y}) scale(${u}) translate(0,-20)`} aria-hidden>
    <rect x={-w / 2} y={-10} width={w} height={20} rx={10} />
    {high && <path d={`M${-w / 2 + 7},4.5 l5,-9 l5,9 z`} className="lbl-icon" />}
    <text x={high ? 6 : 0} y={4} textAnchor="middle">{label}</text>
  </g>;
}

function RiskMap({ features, riskOf, selected, onSelect, label }: {
  features: LeaseFeature[]; riskOf: Record<string, LeaseRisk>; selected: string | null; onSelect: (id: string) => void; label: string;
}) {
  const bounds = useMemo(() => boundsOf(features.map((f) => f.geometry), 0.35), [features]);
  const box = useRef<HTMLDivElement>(null);
  const [u, setU] = useState(2);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el || !bounds) return;
    const [w, s, e, n] = bounds;
    const H = Math.max(200, Math.round(1000 * (n - s) / ((e - w) * Math.cos(((s + n) / 2) * Math.PI / 180))));
    const fit = () => {
      const r = el.getBoundingClientRect();
      const px = Math.min(r.width / 1000, r.height / H);
      if (px > 0) setU(1 / px);
    };
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => ro.disconnect();
  }, [bounds]);
  if (!bounds) return null;
  return <div className="risk-map" ref={box}><GeoCanvas bounds={bounds} label={label}>
    <rect className="geo-bg" x={0} y={0} width={1000} height={5000} />
    {features.map((f) => {
      const r = riskOf[f.properties.lease_id];
      return <GeoPath key={f.properties.lease_id} geometry={f.geometry}
        className={`geo-risk ${r?.level ?? 'low'} ${selected === f.properties.lease_id ? 'selected' : ''}`}
        title={`${f.properties.lease_id} · ${r ? `${Math.round(r.score)} (${r.level})` : ''}`}
        onClick={() => onSelect(f.properties.lease_id)} />;
    })}
    {features.map((f) => <LeaseLabel key={`l${f.properties.lease_id}`} f={f} risk={riskOf[f.properties.lease_id]}
      selected={selected === f.properties.lease_id} u={u} />)}
    <ScaleBar bounds={bounds} />
  </GeoCanvas></div>;
}

/** Flow F1: district command centre. Ranks leases for review; nothing here is a finding. */
export default function CommandCentre({ district, onLease, onOpen }: {
  district: string; onLease: (id: string) => void;
  onOpen: (view: 'recon' | 'halts' | 'cases' | 'audit', id?: string) => void;
}) {
  const { t } = useI18n();
  const [risk, setRisk] = useState<LeaseRisk[] | null>(null);
  const [leases, setLeases] = useState<FeatureCollection<Polygon | MultiPolygon, LeaseProps> | null>(null);
  const [halts, setHalts] = useState<HaltRec[]>([]);
  const [cases, setCases] = useState<CaseListItem[]>([]);
  const [royalty, setRoyalty] = useState<Record<string, number>>({});
  const [sel, setSel] = useState<string | null>(null);
  const [preview, setPreview] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setRisk(null); setRoyalty({});
    const d = district || undefined;
    Promise.all([leaseApi.risk(d), leaseApi.leases({ district: d }), caseApi.halts('pending'), caseApi.cases()])
      .then(([r, l, h, c]) => {
        if (!live) return;
        setRisk(r.leases); setLeases(l); setHalts(h); setCases(c);
        r.leases.forEach((x) => leaseApi.reconciliation(x.lease_id)
          .then((rec) => live && setRoyalty((m) => ({ ...m, [x.lease_id]: rec.royalty.royalty_at_risk_inr })))
          .catch(() => undefined));
      }).catch((e) => live && setError(String(e)));
    return () => { live = false; };
  }, [district]);

  const riskOf = useMemo(() => Object.fromEntries((risk ?? []).map((r) => [r.lease_id, r])), [risk]);
  const propsOf = useMemo(() => Object.fromEntries((leases?.features ?? []).map((f) => [f.properties.lease_id, f.properties])), [leases]);
  const ids = new Set((risk ?? []).map((r) => r.lease_id));
  const pendingHere = halts.filter((h) => ids.has(h.lease_id));
  const openCases = cases.filter((c) => ids.has(c.lease_id) && c.status !== 'closed');
  const quotaRows = (risk ?? []).filter((r) => r.quota_state === 'over' || r.quota_state === 'approaching');
  const royaltyTotal = Object.values(royalty).reduce((a, b) => a + b, 0);
  const royaltyDone = risk ? Object.keys(royalty).length === risk.length : false;
  const pick = (id: string) => { setSel(id); onLease(id); };
  const groups = district ? [district] : DISTRICTS.filter((d) => leases?.features.some((f) => f.properties.district === d));

  const kpis = [
    { icon: <ScanSearch size={15} />, label: t('kpi_leases_monitored'), value: risk?.length ?? '–', foot: t('kpi_leases_foot') },
    { icon: <AlertTriangle size={15} />, label: t('kpi_high_risk'), value: risk ? risk.filter((r) => r.level === 'high').length : '–', foot: t('kpi_high_risk_foot') },
    { icon: <Gauge size={15} />, label: t('kpi_over_quota'), value: risk ? risk.filter((r) => r.quota_state === 'over').length : '–',
      foot: `${risk ? risk.filter((r) => r.quota_state === 'approaching').length : '–'} ${t('kpi_approaching')}` },
    { icon: <Gavel size={15} />, label: t('kpi_halts_pending'), value: pendingHere.length, foot: t('kpi_halts_foot'), go: () => onOpen('halts') },
    { icon: <FolderOpen size={15} />, label: t('kpi_open_cases'), value: openCases.length, foot: t('kpi_cases_foot'), go: () => onOpen('cases') },
    { icon: <IndianRupee size={15} />, label: t('kpi_royalty'), value: royaltyDone ? fmtCrore(royaltyTotal) : '…', foot: t('kpi_royalty_foot'), placeholder: true },
  ];

  return <section className="screen-page iccc">
    <header className="screen-heading">
      <div>
        <div className="eyebrow">{t('flow_f1')} · {district || t('all_districts')}</div>
        <h1>{t('iccc_title')}</h1>
        <p>{t('iccc_description')}</p>
      </div>
      <div className="screen-heading-meta">
        <span className="period-chip">2024-01 → 2025-12</span>
        <button type="button" className="btn ghost" onClick={() => setPreview(true)}><FileText size={14} />{t('report_preview')}</button>
        <a className="btn primary" href={reportUrl(district || undefined)} download><Download size={14} />{t('report_download')}</a>
      </div>
    </header>
    {error && <div className="error" role="alert">{error}</div>}

    <div className="iccc-kpis">
      {kpis.map((k) => {
        const body = <>
          <span className="metric-label">{k.icon}{k.label}</span>
          <span className="metric-value">{k.value}</span>
          <span className="metric-foot">{k.foot}{k.placeholder && <> <em className="tag placeholder">{t('placeholder_rate')}</em> <SimTag /></>}</span>
        </>;
        return k.go ? <button key={k.label} type="button" className="metric iccc-kpi link" onClick={k.go}>{body}</button>
          : <div key={k.label} className="metric iccc-kpi">{body}</div>;
      })}
    </div>

    <div className="iccc-grid">
      <div className="pane map-pane iccc-map">
        <div className="pane-head"><h2>{t('iccc_map')}</h2>
          <div className="geo-legend inline" aria-label={t('map_legend')}>
            <span><i className="lg-risk high" />{t('risk_high')} (≥50)</span>
            <span><i className="lg-risk medium" />{t('risk_medium')} (25–49)</span>
            <span><i className="lg-risk low" />{t('risk_low')}</span>
            <span><i className="lg-risk sel" />{t('selected')}</span>
          </div>
        </div>
        {!leases || !risk ? <div className="pane-empty">{t('loading')}</div>
          : <div className={`iccc-maps n${groups.length}`}>
            {groups.map((g) => <figure key={g} className="iccc-mapcell">
              {groups.length > 1 && <figcaption>{g}</figcaption>}
              <RiskMap features={leases.features.filter((f) => f.properties.district === g)} riskOf={riskOf}
                selected={sel} onSelect={pick} label={`${t('iccc_map')} ${g}`} />
            </figure>)}
          </div>}
        <p className="map-note muted">{t('iccc_map_note')} <SimTag /></p>
      </div>

      <div className="pane list-pane">
        <div className="pane-head"><h2>{t('iccc_top_risk')}</h2><button type="button" className="btn ghost sm" onClick={() => onOpen('audit')}>{t('view_all')}</button></div>
        {!risk ? <div className="pane-empty">{t('loading')}</div> : <ol className="rank-list">
          {risk.slice(0, 6).map((r, i) => {
            const p = propsOf[r.lease_id];
            const top = [...r.factors].sort((a, b) => b.points - a.points)[0];
            return <li key={r.lease_id}>
              <button type="button" className={`rank-item ${sel === r.lease_id ? 'selected' : ''}`} onClick={() => pick(r.lease_id)}
                aria-current={sel === r.lease_id ? 'true' : undefined}>
                <span className="rank-no">{i + 1}</span>
                <span className="rank-body">
                  <span className="rank-top">{r.lease_id}<RiskBadge score={r.score} level={r.level} /></span>
                  <span className="rank-sub">{p?.lessee ?? ''} · {p?.mineral ?? ''}</span>
                  {top && top.points > 0 && <span className="rank-sub">{t(`factor_${top.factor}` as never)}: {top.detail}</span>}
                  <span className="rank-nums">
                    {r.halt_recommended && <span className="flag-chip critical"><Gavel size={12} />{t('halt_recommended')}</span>}
                    {royalty[r.lease_id] > 0 && <span>{t('royalty_short')} {fmtCrore(royalty[r.lease_id])}</span>}
                  </span>
                </span>
              </button>
            </li>;
          })}
        </ol>}
      </div>

      <div className="pane list-pane">
        <div className="pane-head"><h2>{t('iccc_quota')}</h2><span className="muted">{quotaRows.length}</span></div>
        {!risk ? <div className="pane-empty">{t('loading')}</div> : !quotaRows.length
          ? <div className="pane-empty"><CheckCircle2 size={14} /> {t('iccc_quota_none')}</div>
          : <ul className="rank-list">{quotaRows.map((r) => <li key={r.lease_id}>
            <button type="button" className="rank-item" onClick={() => { onLease(r.lease_id); onOpen('recon', r.lease_id); }}>
              <span className="rank-no"><Gauge size={13} /></span>
              <span className="rank-body">
                <span className="rank-top">{r.lease_id}
                  <span className={`state-pill ${r.quota_state === 'over' ? 'critical' : 'review'}`}>
                    {r.quota_state === 'over' ? <AlertTriangle size={12} /> : <Gauge size={12} />}{t(`quota_${r.quota_state}` as never)}</span></span>
                <span className="rank-sub">{r.factors.find((f) => f.factor === 'over_quota')?.detail || t('open_reconciliation')}</span>
              </span>
            </button>
          </li>)}</ul>}
        <div className="pane-head sub"><h2>{t('kpi_halts_pending')}</h2><span className="muted">{pendingHere.length}</span></div>
        <ul className="rank-list">{pendingHere.map((h) => <li key={h.rec_id}>
          <button type="button" className="rank-item" onClick={() => onOpen('halts')}>
            <span className="rank-no"><Gavel size={13} /></span>
            <span className="rank-body"><span className="rank-top">{h.lease_id}<span className="decision-state pending">{t('decision_pending')}</span></span>
              <span className="rank-sub">{h.basis.map((b) => t(`factor_${b}` as never)).join(', ')}</span></span>
          </button></li>)}</ul>
      </div>
    </div>
    <p className="disclaimer">{t('iccc_disclaimer')}</p>

    {preview && <div className="report-dialog" role="dialog" aria-modal="true" aria-label={t('report_preview')}
      onKeyDown={(e) => e.key === 'Escape' && setPreview(false)}>
      <div className="report-box">
        <div className="pane-head"><h2>{t('report_title')} · {district || t('all_districts')}</h2>
          <div className="panel-actions">
            <a className="btn ghost sm" href={reportUrl(district || undefined)} target="_blank" rel="noreferrer"><ExternalLink size={13} />{t('open_new_tab')}</a>
            <button type="button" className="btn ghost sm" onClick={() => setPreview(false)} aria-label={t('close')} autoFocus><X size={14} /></button>
          </div>
        </div>
        <iframe title={t('report_title')} src={reportUrl(district || undefined)} />
      </div>
    </div>}
  </section>;
}
