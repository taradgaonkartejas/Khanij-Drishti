import { useEffect, useMemo, useState } from 'react';
import { ArrowRight, FileText, Info, MapPinned, Satellite } from 'lucide-react';
import type { FeatureCollection, MultiPolygon, Polygon } from 'geojson';
import { fileUrl, leaseApi, type AuditResult, type AuditRow, type CandidateProps, type LeaseDetail, type LeaseRisk, type Layer } from '../api';
import { useI18n } from '../i18n';
import { GeoCanvas, GeoImage, GeoPath, ScaleBar, boundsOf } from './GeoCanvas';
import { FlagChip, LeaseTag, ReviewState, RiskBadge, SimTag, SourceFilter, ha, matchesSource, validity, type Source } from './leaseShared';

export default function LeaseAudit({ district, officer, selected, onSelect, onReviewChange }: {
  district: string; officer: string; selected: string | null; onSelect: (id: string) => void;
  onReviewChange: (leaseId: string) => void;
}) {
  const { t } = useI18n();
  const [audit, setAudit] = useState<AuditResult | null>(null);
  const [risk, setRisk] = useState<Record<string, LeaseRisk>>({});
  const [error, setError] = useState<string | null>(null);
  const [source, setSource] = useState<Source>('all');
  const list = (audit?.leases ?? []).filter((l) => matchesSource(source, l.simulated));

  useEffect(() => {
    let live = true;
    setAudit(null);
    Promise.all([leaseApi.audit(district || undefined), leaseApi.risk(district || undefined)])
      .then(([a, r]) => {
        if (!live) return;
        setAudit(a);
        setRisk(Object.fromEntries(r.leases.map((x) => [x.lease_id, x])));
        if (!selected || !a.leases.some((l) => l.lease_id === selected)) if (a.leases[0]) onSelect(a.leases[0].lease_id);
      })
      .catch((e) => live && setError(String(e)));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [district]);

  const row = audit?.leases.find((l) => l.lease_id === selected) ?? null;

  return <section className="screen-page">
    <header className="screen-heading">
      <div>
        <div className="eyebrow">{t('flow_f2')} · {district || t('all_districts')}</div>
        <h1>{t('lease_audit_title')}</h1>
        <p>{t('lease_audit_description')}</p>
      </div>
      {audit && <div className="screen-heading-meta">
        <span className="overview-scope"><Satellite size={15} />{audit.runs.length
          ? audit.runs.map((r) => `${r.before_date} → ${r.after_date}`).join(' · ') : t('no_satellite_run')}</span>
        <span className="overview-scope"><MapPinned size={15} />{audit.flagged_count} / {audit.lease_count} {t('leases_flagged')}</span>
        <SourceFilter value={source} onChange={setSource} />
      </div>}
    </header>
    {error && <div className="error" role="alert"><Info size={16} />{t('api_error')} <small>({error})</small></div>}
    <div className="sample-notice" role="note"><Info size={17} aria-hidden="true" /><span>{t('audit_notice')}</span><strong>{t('sample_data')}</strong></div>
    <div className="three-pane">
      <aside className="pane list-pane" aria-label={t('lease_ranking')}>
        <div className="pane-head"><h2>{t('lease_ranking')}</h2><span className="muted">{list.length} {t('leases')}</span></div>
        {!audit && <div className="pane-empty">{t('loading')}</div>}
        <ol className="rank-list">
          {audit && !list.length && <li className="pane-empty">{t('source_none')}</li>}
          {list.map((l) => <li key={l.lease_id}>
            <button type="button" className={`rank-item ${l.lease_id === selected ? 'selected' : ''}`} aria-pressed={l.lease_id === selected}
              onClick={() => onSelect(l.lease_id)}>
              <span className="rank-no">{l.rank}</span>
              <span className="rank-body">
                <span className="rank-top"><strong>{l.lease_id}</strong>{risk[l.lease_id] && <RiskBadge score={risk[l.lease_id].score} level={risk[l.lease_id].level} />}</span>
                <span className="rank-sub">{l.lessee} · {l.mineral}</span>
                <span className="rank-nums"><span>{t('outside_lease')} <b>{ha(l.outside_change_m2)} ha</b></span><span>{t('inside_lease')} <b>{ha(l.inside_change_m2)} ha</b></span></span>
                <span className="flag-row">{l.flags.map((f) => <FlagChip key={f} flag={f} />)}</span>
              </span>
            </button>
          </li>)}
        </ol>
      </aside>
      <LeaseMapPane row={row} />
      <LeaseDetailPane row={row} risk={row ? risk[row.lease_id] : undefined} officer={officer} onReviewChange={onReviewChange} />
    </div>
  </section>;
}

function useLeaseGeo(leaseId: string | null) {
  const [detail, setDetail] = useState<LeaseDetail | null>(null);
  const [cands, setCands] = useState<FeatureCollection<Polygon | MultiPolygon, CandidateProps> | null>(null);
  useEffect(() => {
    let live = true;
    setDetail(null); setCands(null);
    if (!leaseId) return;
    Promise.all([leaseApi.lease(leaseId), leaseApi.candidates(leaseId)])
      .then(([d, c]) => { if (live) { setDetail(d); setCands(c); } }).catch(() => undefined);
    return () => { live = false; };
  }, [leaseId]);
  return { detail, cands, setCands };
}

function LeaseMapPane({ row }: { row: AuditRow | null }) {
  const { t } = useI18n();
  const { detail, cands } = useLeaseGeo(row?.lease_id ?? null);
  const [layers, setLayers] = useState<Layer[]>([]);
  useEffect(() => {
    if (!row) return;
    leaseApi.allLayers(row.aoi_id).then(setLayers).catch(() => setLayers([]));
  }, [row?.aoi_id]);
  const bounds = useMemo(() => detail ? boundsOf([detail.audit_buffer.geometry, detail.lease.geometry], 0.18) : null, [detail]);
  const after = useMemo(() => nearestS2(layers, row?.after_date ?? null), [layers, row?.after_date]);

  return <main className="pane map-pane" aria-label={t('lease_map')}>
    {!row || !bounds || !detail ? <div className="pane-empty">{t('loading')}</div> : <>
      <GeoCanvas bounds={bounds} label={`${t('lease_map')} ${row.lease_id}`}>
        <rect className="geo-bg" x={0} y={0} width={1000} height={5000} />
        {after?.bounds && <GeoImage href={fileUrl(after.url)} bounds={after.bounds} opacity={0.92} />}
        <GeoPath geometry={detail.audit_buffer.geometry} className="geo-ring" title={t('audit_ring')} />
        <GeoPath geometry={detail.lease.geometry} className="geo-lease" title={row.lease_id} />
        {cands?.features.map((f) => <GeoPath key={f.properties.candidate_id} geometry={f.geometry}
          className={`geo-cand ${f.properties.location} ${f.properties.review_status}`}
          title={`${f.properties.candidate_id} · ${ha(f.properties.area_m2)} ha · ${f.properties.review_status}`} />)}
        <ScaleBar bounds={bounds} />
      </GeoCanvas>
      <div className="geo-legend" aria-label={t('map_legend')}>
        <span><i className="lg-lease" />{t('lease_boundary')} <SimTag /></span>
        <span><i className="lg-ring" />{t('audit_ring')} ({row.buffer_m} m)</span>
        <span><i className="lg-out" />{t('change_outside')}</span>
        <span><i className="lg-in" />{t('change_inside')}</span>
        {after && <span className="muted">S2 {after.acq_date}</span>}
      </div>
    </>}
  </main>;
}

export function nearestS2(layers: Layer[], date: string | null, kind = 's2_truecolor'): Layer | null {
  const s2 = layers.filter((l) => l.kind === kind && l.bounds && (l.cloud_pct ?? 0) < 20);
  if (!s2.length) return null;
  if (!date) return s2.at(-1) ?? null;
  const target = Date.parse(date);
  return s2.reduce((a, b) => Math.abs(Date.parse(b.acq_date ?? '') - target) < Math.abs(Date.parse(a.acq_date ?? '') - target) ? b : a);
}

function LeaseDetailPane({ row, risk, officer, onReviewChange }: { row: AuditRow | null; risk?: LeaseRisk; officer: string; onReviewChange: (id: string) => void }) {
  const { t } = useI18n();
  const [caseMsg, setCaseMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => setCaseMsg(null), [row?.lease_id]);
  if (!row) return <aside className="pane detail-pane"><div className="pane-empty">{t('select_lease')}</div></aside>;
  const flagged = row.flags.includes('outside_boundary_candidate') || row.flags.includes('activity_after_lease_expiry');
  const openCase = () => {
    setBusy(true);
    leaseApi.openCase({ lease_id: row.lease_id, officer, note: t('case_from_audit') })
      .then((c) => setCaseMsg(`${t('case_opened')} ${c.case_id}`)).catch((e) => setCaseMsg(String(e.message ?? e)))
      .finally(() => setBusy(false));
  };
  return <aside className="pane detail-pane" aria-label={t('lease_details')}>
    <div className="panel-heading"><h2>{t('lease_details')}</h2>
      <span className={`state-pill ${flagged ? 'review' : 'ok'}`}>{flagged ? t('needs_officer_review') : t('no_boundary_issue')}</span></div>
    <div className="site-card">
      <div className="site-name">{row.lease_id} <LeaseTag simulated={row.simulated} quality={row.boundary_quality} /></div>
      <div className="site-sub">{row.lessee}</div>
      <div className="site-sub">{row.mineral} · {row.district} · {row.lease_area_ha} ha · {validity(row.valid_from, row.valid_to, t('lease_valid'), t('validity_unknown'))}</div>
      {!row.simulated && <div className="uncertainty">{t('real_lease_audit_note')}</div>}
    </div>
    <div className="metric-grid">
      <div className="metric"><span className="metric-label">{t('change_outside')}</span><strong className="metric-value">{ha(row.outside_change_m2)} ha</strong>
        <span className="metric-foot">{t('within_ring')} {row.buffer_m} m</span></div>
      <div className="metric"><span className="metric-label">{t('change_inside')}</span><strong className="metric-value">{ha(row.inside_change_m2)} ha</strong>
        <span className="metric-foot">{t('permitted_area')}</span></div>
    </div>
    <div className="uncertainty"><Info size={14} />{t('change_uncertainty')}</div>
    <div className="section-label">{t('flags')}</div>
    <div className="flag-row">{row.flags.map((f) => <FlagChip key={f} flag={f} />)}</div>
    {risk && <>
      <div className="section-label">{t('risk_why')}</div>
      <ul className="factor-list">{risk.factors.filter((f) => f.points >= 1).slice(0, 3).map((f) =>
        <li key={f.factor}><b>{Math.round(f.points)}</b><span>{t(`factor_${f.factor}` as never) || f.factor}: {f.detail}</span></li>)}</ul>
    </>}
    <div className="section-label">{t('candidates')} ({row.candidates.length})</div>
    <ul className="cand-mini">{row.candidates.slice(0, 6).map((c) => <li key={c.candidate_id}>
      <span>{c.candidate_id}</span><span>{t('outside_short')} {ha(c.outside_m2)} · {t('inside_short')} {ha(c.inside_m2)} ha</span><ReviewState status={c.review_status} /></li>)}</ul>
    <div className="section-label">{t('evidence_source')}</div>
    <div className="source-row"><span>{t('satellite_pair')}</span><strong>{row.before_date ?? '–'} → {row.after_date ?? '–'}</strong></div>
    <div className="source-row"><span>{t('method')}</span><span>Sentinel-2 dBSI / dNDVI</span></div>
    <div className="panel-actions">
      <button className="btn primary" type="button" onClick={() => onReviewChange(row.lease_id)} disabled={!row.job_id}>
        {t('review_change')} <ArrowRight size={15} /></button>
      <button className="btn" type="button" onClick={openCase} disabled={busy || !row.simulated} title={row.simulated ? undefined : t('real_lease_no_case')}><FileText size={15} />{t('open_case_now')}</button>
      {caseMsg && <div className="action-msg" role="status">{caseMsg}</div>}
    </div>
    <div className="disclaimer">{t('audit_disclaimer')}</div>
  </aside>;
}
