import { useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, CircleHelp, Clock3, Database, Info, X, XCircle } from 'lucide-react';
import type { FeatureCollection, MultiPolygon, Polygon } from 'geojson';
import { leaseApi, type LeaseProps, type ReconGap, type Reconciliation as Recon } from '../api';
import { fmtCrore } from '../format';
import { useI18n } from '../i18n';
import { ReconChart, SERIES, fmtT, type SeriesKey } from './ReconChart';
import { SimTag } from './leaseShared';

interface Drill { title: string; ids: string[] }

/** Flow F4: measured vs e-TP vs weighbridge vs MCDR vs quota, royalty at risk, and drill-down to source records. */
export default function Reconciliation({ district, leaseId, onLease }: {
  district: string; leaseId: string | null; onLease: (id: string) => void;
}) {
  const { t } = useI18n();
  const [leases, setLeases] = useState<FeatureCollection<Polygon | MultiPolygon, LeaseProps> | null>(null);
  const [rec, setRec] = useState<Recon | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [drill, setDrill] = useState<Drill | null>(null);

  useEffect(() => {
    leaseApi.leases({ district: district || undefined }).then((all) => {
      // Real leases have no connected dispatch records, so only simulated leases are reconciled.
      const fc = { ...all, features: all.features.filter((f) => f.properties.simulated) };
      setLeases(fc);
      if (!leaseId || !fc.features.some((f) => f.properties.lease_id === leaseId)) {
        if (fc.features[0]) onLease(fc.features[0].properties.lease_id);
      }
    }).catch((e) => setError(String(e)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [district]);

  useEffect(() => {
    let live = true;
    setRec(null); setDrill(null);
    if (!leaseId) return;
    leaseApi.reconciliation(leaseId).then((r) => live && setRec(r)).catch((e) => live && setError(String(e)));
    return () => { live = false; };
  }, [leaseId]);

  const q = rec?.quantities;
  const tiles: { k: SeriesKey | 'quota'; value: number; foot: string; ids: string[] }[] = q ? [
    { k: 'measured', value: q.measured_t.value, foot: `± ${fmtT(q.measured_t.uncertainty_t_1sigma)} (1σ) · ${q.measured_t.bulk_density_t_m3} t/m³`, ids: q.measured_t.sources },
    { k: 'dispatched', value: q.dispatched_t.value, foot: `${q.dispatched_t.passes.toLocaleString('en-IN')} ${t('passes')}`, ids: q.dispatched_t.sources },
    { k: 'weighed', value: q.weighed_t.value, foot: t('weighbridge_foot'), ids: q.weighed_t.sources },
    { k: 'declared', value: q.declared_t.value, foot: t('mcdr_foot'), ids: q.declared_t.sources },
    { k: 'quota', value: q.allowed_t.value, foot: t(`quota_${rec!.quota_state}` as never), ids: q.allowed_t.sources },
  ] : [];

  return <section className="screen-page">
    <header className="screen-heading">
      <div>
        <div className="eyebrow">{t('flow_f4')} · {district || t('all_districts')}</div>
        <h1>{t('recon_title')}</h1>
        <p>{t('recon_description')}</p>
      </div>
      <div className="screen-heading-meta">
        {rec && <span className="period-chip"><Clock3 size={13} />{rec.period.start} → {rec.period.end} · {rec.period.months} {t('months')}</span>}
        <label className="inline-select"><span>{t('lease')}</span>
          <select value={leaseId ?? ''} onChange={(e) => onLease(e.target.value)}>
            {leases?.features.map((f) => <option key={f.properties.lease_id} value={f.properties.lease_id}>
              {f.properties.lease_id} · {f.properties.mineral}</option>)}
          </select></label>
      </div>
    </header>
    {error && <div className="error" role="alert"><Info size={16} />{t('api_error')} <small>({error})</small></div>}
    {!rec ? <div className="pane pane-empty">{t('loading')}</div> : <div className="two-pane recon-layout">
      <main className="pane recon-main">
        <div className="recon-tiles">
          {tiles.map((tile) => <button key={tile.k} type="button" className={`metric recon-tile ${tile.k === 'quota' ? `quota-${rec.quota_state}` : ''}`}
            onClick={() => setDrill({ title: t(`series_${tile.k}` as never), ids: tile.ids })}>
            <span className="metric-label"><i className={`sw s-${tile.k}`} />{t(`series_${tile.k}` as never)}</span>
            <span className="metric-value">{fmtT(tile.value)}</span>
            <span className="metric-foot">{tile.foot}</span>
          </button>)}
        </div>
        <section className="chart-card" aria-labelledby="recon-chart-h">
          <div className="pane-head"><h2 id="recon-chart-h">{t('recon_chart_title')}</h2><span className="muted">{t('recon_chart_hint')}</span></div>
          <ReconChart months={rec.monthly} />
        </section>
        <section className="table-card" aria-labelledby="recon-table-h">
          <div className="pane-head"><h2 id="recon-table-h">{t('recon_table_title')}</h2><span className="muted">{t('recon_table_hint')}</span></div>
          <div className="table-scroll">
            <table className="recon-table">
              <thead><tr><th scope="col">{t('month')}</th>{SERIES.map((k) => <th key={k} scope="col"><i className={`sw s-${k}`} />{t(`series_${k}` as never)}</th>)}
                <th scope="col">{t('series_quota')}</th></tr></thead>
              <tbody>
                {rec.monthly.map((m) => <tr key={m.month} className={m.after_expiry ? 'after-expiry' : ''}>
                  <th scope="row">{m.month}{m.after_expiry && <span className="tag-expired"><Clock3 size={11} />{t('after_lease_expiry')}</span>}</th>
                  {SERIES.map((k) => {
                    const v = m[`${k}_t` as const]; const id = m.sources[k];
                    return <td key={k}>{v == null ? <span className="muted">–</span> : id
                      ? <button type="button" className="cell-link" onClick={() => setDrill({ title: `${t(`series_${k}` as never)} · ${m.month}`, ids: [id] })}>
                        {fmtT(v)}{k === 'measured' && m.measured_unc_t_1sigma ? <small> ± {fmtT(m.measured_unc_t_1sigma)}</small> : null}</button>
                      : fmtT(v)}</td>;
                  })}
                  <td className="muted">{fmtT(m.allowed_t)}</td>
                </tr>)}
              </tbody>
            </table>
          </div>
        </section>
      </main>
      <aside className="pane detail-pane recon-side" aria-label={t('royalty_at_risk')}>
        {drill ? <DrillDown drill={drill} records={rec.records} onClose={() => setDrill(null)} /> : <>
          <div className="royalty-card">
            <div className="royalty-head"><span className="section-label">{t('royalty_at_risk')}</span><SimTag /></div>
            <div className="royalty-value">{fmtCrore(rec.royalty.royalty_at_risk_inr)}</div>
            <div className="uncertainty">{rec.royalty.royalty_at_risk_unc_inr_1sigma
              ? `± ${fmtCrore(rec.royalty.royalty_at_risk_unc_inr_1sigma)} (1σ, ${t('from_survey_uncertainty')})` : t('no_measurement_uncertainty')}</div>
            <dl className="royalty-terms">
              <div><dt>{t('gap_unaccounted_removal')}</dt><dd>{fmtT(rec.royalty.unaccounted_t)}</dd></div>
              <div><dt>{t('gap_transit_mismatch')}</dt><dd>{fmtT(rec.royalty.overweight_t)}</dd></div>
              <div><dt>{t('gap_under_declaration')}</dt><dd>{fmtT(rec.royalty.undeclared_t)}</dd></div>
              <div><dt>{t('royalty_rate')}</dt><dd>₹{rec.royalty.rate_inr_per_t}/t <em className="tag placeholder">{t('placeholder')}</em></dd></div>
            </dl>
            <p className="muted small">{rec.royalty.formula}</p>
            <button type="button" className="btn ghost" onClick={() => setDrill({ title: t('royalty_at_risk'), ids: rec.royalty.sources })}>
              <Database size={14} />{t('show_sources')} ({rec.royalty.sources.length})</button>
          </div>
          <div className="section-label">{t('recon_gaps')}</div>
          <ul className="gap-list">
            {rec.gaps.map((g) => <GapRow key={g.gap} g={g} onOpen={() => setDrill({ title: t(`gap_${g.gap}` as never), ids: g.sources })} />)}
          </ul>
          <div className="section-label">{t('recon_checks')}</div>
          <ul className="check-list">
            {rec.checks.map((c) => <li key={c.check}>
              <button type="button" className={`check-row ${c.status}`} onClick={() => c.sources.length && setDrill({ title: t(`check_${c.check}` as never), ids: c.sources })}
                disabled={!c.sources.length}>
                <span className="check-status">{c.status === 'pass' ? <CheckCircle2 size={14} /> : c.status === 'fail' ? <XCircle size={14} />
                  : c.status === 'warn' ? <AlertTriangle size={14} /> : <CircleHelp size={14} />}{t(`status_${c.status}` as never)}</span>
                <strong>{t(`check_${c.check}` as never)}</strong><span className="muted">{c.detail}</span>
              </button></li>)}
          </ul>
          <p className="disclaimer">{rec.disclaimer} {rec.conversion.note}</p>
        </>}
      </aside>
    </div>}
  </section>;
}

function GapRow({ g, onOpen }: { g: ReconGap; onOpen: () => void }) {
  const { t } = useI18n();
  return <li><button type="button" className={`gap-row ${g.flagged ? 'flagged' : 'ok'}`} onClick={onOpen}>
    <span className="gap-top"><strong>{t(`gap_${g.gap}` as never)}</strong>
      <span className={`state-pill ${g.flagged ? 'review' : 'ok'}`}>{g.flagged ? <AlertTriangle size={12} /> : <CheckCircle2 size={12} />}
        {t(g.flagged ? 'gap_flagged' : 'gap_within')}</span></span>
    <span className="gap-nums"><b>{fmtT(g.value_t)}</b> ({g.pct_of_reference}%) · {t('threshold')} {fmtT(g.threshold_t)}</span>
    <span className="muted">{g.formula} · {g.sources.length} {t('source_records')}</span>
  </button></li>;
}

function DrillDown({ drill, records, onClose }: { drill: Drill; records: Recon['records']; onClose: () => void }) {
  const { t } = useI18n();
  const shown = drill.ids.slice(0, 60);
  return <div className="drill">
    <div className="drill-head"><div><div className="section-label">{t('source_records')}</div><h2>{drill.title}</h2>
      <span className="muted">{drill.ids.length} {t('source_records')}{drill.ids.length > shown.length ? ` · ${t('showing_first')} ${shown.length}` : ''}</span></div>
      <button type="button" className="btn ghost" onClick={onClose} aria-label={t('close')}><X size={16} /></button></div>
    <ul className="record-list">
      {shown.map((id) => {
        const r = records[id];
        return <li key={id} className="record">
          <div className="record-id"><Database size={13} /><code>{id}</code>{r?.simulated ? <SimTag /> : null}</div>
          {r ? <dl>{Object.entries(r).filter(([k]) => !['record_id', 'simulated'].includes(k)).map(([k, v]) =>
            <div key={k}><dt>{k}</dt><dd>{typeof v === 'number' ? v.toLocaleString('en-IN') : String(v)}</dd></div>)}</dl>
            : <p className="muted small">{t('record_external')}</p>}
        </li>;
      })}
    </ul>
  </div>;
}
