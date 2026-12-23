import { useEffect, useMemo, useState } from 'react';
import { Check, FileText, Info, RotateCcw, Satellite, X } from 'lucide-react';
import type { FeatureCollection, MultiPolygon, Polygon } from 'geojson';
import { fileUrl, leaseApi, type CandidateProps, type ChangeRun, type LeaseDetail, type LeaseProps, type Layer } from '../api';
import { useI18n } from '../i18n';
import { GeoCanvas, GeoImage, GeoPath, ScaleBar, boundsOf, type Bounds } from './GeoCanvas';
import { nearestS2 } from './LeaseAudit';
import { LeaseTag, ReviewState, ha, MINERALS, MINERAL_RAMP, type MineralIndex } from './leaseShared';
import { SwipeMap, type SwipeBasemap } from './SwipeMap';

type Zoom = 'lease' | 'area';
type Sensor = 's2' | 'liss4';
type Composite = 'natural' | 'false' | 'mineral';


export default function ChangeReview({ district, officer, leaseId, onLease, theme }: {
  district: string; officer: string; leaseId: string | null; onLease: (id: string) => void; theme: 'light' | 'dark';
}) {
  const { t } = useI18n();
  const [leases, setLeases] = useState<FeatureCollection<Polygon | MultiPolygon, LeaseProps> | null>(null);
  const [detail, setDetail] = useState<LeaseDetail | null>(null);
  const [cands, setCands] = useState<FeatureCollection<Polygon | MultiPolygon, CandidateProps> | null>(null);
  const [run, setRun] = useState<ChangeRun | null>(null);
  const [layers, setLayers] = useState<Layer[]>([]);
  const [split, setSplit] = useState(50);
  const [showMask, setShowMask] = useState(true);
  const [zoom, setZoom] = useState<Zoom>('lease');
  const [basemap, setBasemap] = useState<SwipeBasemap>('theme');
  // LISS-IV 5.8 m is the default view where a prepared pair exists (sharper than Sentinel-2 10 m); Sentinel-2 otherwise.
  const [sensor, setSensor] = useState<Sensor>('liss4');
  const [composite, setComposite] = useState<Composite>('natural');
  const [mineral, setMineral] = useState<MineralIndex>('ironoxide');
  const [mapFailed, setMapFailed] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [note, setNote] = useState('');
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    leaseApi.leases({ district: district || undefined }).then((fc) => {
      setLeases(fc);
      if (!leaseId || !fc.features.some((f) => f.properties.lease_id === leaseId)) {
        if (fc.features[0]) onLease(fc.features[0].properties.lease_id);
      }
    }).catch((e) => setError(String(e)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [district]);

  const lease = leases?.features.find((f) => f.properties.lease_id === leaseId) ?? null;
  const aoi = lease?.properties.aoi_id ?? null;

  useEffect(() => {
    let live = true;
    setDetail(null); setCands(null); setSelected(null); setMsg(null);
    if (!leaseId) return;
    Promise.all([leaseApi.lease(leaseId), leaseApi.candidates(leaseId)])
      .then(([d, c]) => { if (live) { setDetail(d); setCands(c); setSelected(c.features[0]?.properties.candidate_id ?? null); } })
      .catch((e) => live && setError(String(e)));
    return () => { live = false; };
  }, [leaseId]);

  useEffect(() => {
    let live = true;
    setRun(null); setLayers([]);
    if (!aoi) return;
    leaseApi.latestRun(aoi).then((r) => live && setRun(r)).catch(() => live && setRun(null));
    leaseApi.allLayers(aoi).then((l) => live && setLayers(l)).catch(() => undefined);
    return () => { live = false; };
  }, [aoi]);

  // LISS-IV 5 m pair (open data, NRSC/ISRO) when it has been prepared for this AOI: earliest = before, latest = after.
  // Natural colour (RGB) by default; LISS-IV has no blue band, so its natural colour is simulated (see liss4_overlays.py).
  const liss = useMemo(() => {
    const of = (kind: string) => layers.filter((l) => l.kind === kind && l.bounds && l.acq_date)
      .sort((a, b) => (a.acq_date ?? '').localeCompare(b.acq_date ?? ''));
    const nat = of('liss4_natural');
    return composite === 'natural' && nat.length >= 2 ? nat : of('liss4_falsecolor');
  }, [layers, composite]);
  const s2Kind = composite === 'natural' ? 's2_truecolor' : composite === 'mineral' ? `s2_min_${mineral}` : 's2_swir_falsecolor';
  const hasMineral = useMemo(() => layers.some((l) => l.kind.startsWith('s2_min_')), [layers]);
  // Mineral indices exist for Sentinel-2 only (LISS-IV has no SWIR bands).
  const useLiss = sensor === 'liss4' && liss.length >= 2 && composite !== 'mineral';
  const before = useMemo(() => useLiss ? liss[0] : nearestS2(layers, run?.before_date ?? null, s2Kind), [useLiss, liss, layers, run, s2Kind]);
  const after = useMemo(() => useLiss ? liss.at(-1) ?? null : nearestS2(layers, run?.after_date ?? null, s2Kind), [useLiss, liss, layers, run, s2Kind]);
  const beforeDate = useLiss ? before?.acq_date : before?.acq_date ?? run?.before_date;
  const afterDate = useLiss ? after?.acq_date : after?.acq_date ?? run?.after_date;
  const areaBounds = (run?.overlay?.bounds_wgs84 ?? after?.bounds ?? null) as Bounds | null;
  const leaseBounds = useMemo(() => detail ? boundsOf([detail.audit_buffer.geometry, ...(cands?.features.map((f) => f.geometry) ?? [])], 0.15) : null, [detail, cands]);
  const bounds = zoom === 'area' && areaBounds ? areaBounds : leaseBounds;
  const cand = cands?.features.find((f) => f.properties.candidate_id === selected)?.properties ?? null;
  const splitX = bounds ? split * 10 : 0;

  const review = (decision: 'accept' | 'reject' | 'reset') => {
    if (!cand) return;
    if (decision === 'reject' && !note.trim()) { setMsg(t('reason_required')); return; }
    leaseApi.review(cand.job_id, cand.candidate_id, { officer, decision, note: note.trim() || undefined })
      .then((r) => {
        setCands((fc) => fc && { ...fc, features: fc.features.map((f) => f.properties.candidate_id === cand.candidate_id
          ? { ...f, properties: { ...f.properties, review_status: r.review_status, reviewed_by: officer, review_note: note || null } } : f) });
        setNote(''); setMsg(t(`review_${r.review_status}` as never));
      })
      .catch((e) => setMsg(String(e.message ?? e)));
  };
  const openCase = () => {
    if (!leaseId) return;
    leaseApi.openCase({ lease_id: leaseId, officer, note: cand ? `${t('case_from_candidate')} ${cand.candidate_id}` : undefined })
      .then((c) => setMsg(`${t('case_opened')} ${c.case_id}`)).catch((e) => setMsg(String(e.message ?? e)));
  };

  return <section className="screen-page">
    <header className="screen-heading">
      <div>
        <div className="eyebrow">{t('workflow_change')} · {district || t('all_districts')}</div>
        <h1>{t('change_review_title')}</h1>
        <p>{t('change_review_description')}</p>
      </div>
      <div className="screen-heading-meta">
        <label className="inline-select"><span>{t('lease')}</span>
          <select value={leaseId ?? ''} onChange={(e) => onLease(e.target.value)}>
            {leases?.features.map((f) => <option key={f.properties.lease_id} value={f.properties.lease_id}>
              {f.properties.lease_id} · {f.properties.mineral}{f.properties.simulated ? '' : ` · ${t('real_lease_tag')}`}</option>)}
          </select></label>
      </div>
    </header>
    {error && <div className="error" role="alert"><Info size={16} />{t('api_error')} <small>({error})</small></div>}
    <div className="two-pane">
      <main className="pane map-pane swipe-pane" aria-label={t('before_after')}>
        <div className="swipe-toolbar">
          <div className="seg" role="group" aria-label={t('zoom_to')}>
            {(['lease', 'area'] as Zoom[]).map((z) => <button key={z} type="button" className={zoom === z ? 'on' : ''} aria-pressed={zoom === z}
              onClick={() => setZoom(z)} disabled={z === 'area' && !areaBounds}>{t(z === 'lease' ? 'zoom_lease' : 'zoom_area')}</button>)}
          </div>
          <label className="map-toggle"><input type="checkbox" checked={showMask} onChange={(e) => setShowMask(e.target.checked)}
            disabled={!run?.overlay} />{t('change_mask')}</label>
          {liss.length >= 2 && <div className="seg" role="group" aria-label={t('imagery_source')}>
            {(['s2', 'liss4'] as Sensor[]).map((k) => <button key={k} type="button" className={sensor === k ? 'on' : ''} aria-pressed={sensor === k}
              onClick={() => setSensor(k)}>{t(k === 's2' ? 'sensor_s2' : 'sensor_liss4')}</button>)}
          </div>}
          <div className="seg" role="group" aria-label={t('composite')}>
            {(['natural', 'false', 'mineral'] as Composite[]).filter((k) => k !== 'mineral' || hasMineral).map((k) => <button key={k} type="button"
              className={composite === k ? 'on' : ''} aria-pressed={composite === k}
              onClick={() => setComposite(k)}>{t(`composite_${k}` as never)}</button>)}
          </div>
          {composite === 'mineral' && <label className="map-toggle">{t('mineral_index')}
            <select value={mineral} onChange={(e) => setMineral(e.target.value as MineralIndex)} aria-label={t('mineral_index')}>
              {MINERALS.map((m) => <option key={m} value={m}>{t(`mineral_${m}` as never)}</option>)}
            </select></label>}
          {!mapFailed && <div className="seg" role="group" aria-label={t('basemap')}>
            {(['theme', 'satellite'] as SwipeBasemap[]).map((b) => <button key={b} type="button" className={basemap === b ? 'on' : ''} aria-pressed={basemap === b}
              onClick={() => setBasemap(b)}>{t(b === 'theme' ? 'basemap_theme' : 'basemap_satellite')}</button>)}
          </div>}
          <span className="swipe-dates"><Satellite size={14} />{t('before')} <b>{beforeDate ?? '–'}</b> · {t('after')} <b>{afterDate ?? '–'}</b></span>
        </div>
        {!bounds || !detail ? <div className="pane-empty">{run === null && aoi ? t('no_satellite_run') : t('loading')}</div> : !mapFailed ? <div className="swipe-stage">
          <SwipeMap theme={theme} basemap={basemap} bounds={bounds}
            before={before?.bounds ? { url: fileUrl(before.url), bounds: before.bounds as Bounds } : null}
            after={after?.bounds ? { url: fileUrl(after.url), bounds: after.bounds as Bounds } : null}
            mask={run?.overlay?.bounds_wgs84 ? { url: fileUrl(run.overlay.url), bounds: run.overlay.bounds_wgs84 as Bounds } : null}
            showMask={showMask} lease={detail.lease.geometry} ring={detail.audit_buffer.geometry} candidates={cands}
            selected={selected} onSelect={setSelected} split={split} onSplit={setSplit}
            beforeLabel={`${t('before')} ${beforeDate ?? ''}`}
            afterLabel={`${t('after')} ${afterDate ?? ''}`} onFail={() => setMapFailed(true)} />
        </div> : <div className="swipe-stage">
          <GeoCanvas bounds={bounds} label={t('before_after')}>
            <defs><clipPath id="kd-after-clip"><rect x={splitX} y={0} width={1000} height={5000} /></clipPath></defs>
            <rect className="geo-bg" x={0} y={0} width={1000} height={5000} />
            {before?.bounds && <GeoImage href={fileUrl(before.url)} bounds={before.bounds} />}
            {after?.bounds && <g clipPath="url(#kd-after-clip)"><GeoImage href={fileUrl(after.url)} bounds={after.bounds} /></g>}
            {showMask && run?.overlay?.bounds_wgs84 && <g clipPath="url(#kd-after-clip)">
              <GeoImage href={fileUrl(run.overlay.url)} bounds={run.overlay.bounds_wgs84} opacity={0.85} /></g>}
            <GeoPath geometry={detail.audit_buffer.geometry} className="geo-ring" />
            <GeoPath geometry={detail.lease.geometry} className="geo-lease" />
            {cands?.features.map((f) => <GeoPath key={f.properties.candidate_id} geometry={f.geometry}
              className={`geo-cand ${f.properties.location} ${f.properties.review_status} ${f.properties.candidate_id === selected ? 'selected' : ''}`}
              title={`${f.properties.candidate_id} · ${ha(f.properties.area_m2)} ha`} onClick={() => setSelected(f.properties.candidate_id)} />)}
            <line className="swipe-line" x1={splitX} x2={splitX} y1={0} y2={5000} />
            <ScaleBar bounds={bounds} />
          </GeoCanvas>
          <span className="swipe-label left">{t('before')} {before?.acq_date}</span>
          <span className="swipe-label right">{t('after')} {after?.acq_date}</span>
        </div>}
        {mapFailed && <label className="swipe-slider"><span className="visually-hidden">{t('swipe')}</span>
          <input type="range" min={0} max={100} value={split} onChange={(e) => setSplit(+e.target.value)} aria-label={t('swipe')} /></label>}
        <div className="geo-legend">
          <span><i className="lg-lease" />{t('lease_boundary')} <LeaseTag simulated={lease?.properties.simulated} quality={lease?.properties.boundary_quality} /></span>
          <span><i className="lg-ring" />{t('audit_ring')}</span>
          <span><i className="lg-mask" />{t('change_mask')}</span>
          <span><i className="lg-sel" />{t('selected')}</span>
          {composite === 'mineral' && <span className="ramp-key">{t('mineral_low')}<i className="ramp" style={{ background: MINERAL_RAMP }} />{t('mineral_high')}</span>}
          <span className="credit">{t(useLiss ? (before?.kind === 'liss4_natural' ? 'liss4_credit_natural' : 'liss4_credit')
            : composite === 'mineral' ? 'mineral_legend' : composite === 'natural' ? 's2_legend_natural' : 's2_legend_false')}</span>
        </div>
        {composite === 'mineral' && <div className="uncertainty swipe-note"><Info size={14} />{t('mineral_note')}</div>}
        {useLiss && run && <div className="uncertainty swipe-note"><Info size={14} />{t('liss4_mask_note')}</div>}
      </main>
      <aside className="pane detail-pane" aria-label={t('candidates')}>
        <div className="panel-heading"><h2>{t('candidates')}</h2>
          {run && <span className="muted">{run.candidate_count} {t('in_area')}</span>}</div>
        <ul className="cand-list">
          {cands?.features.length === 0 && <li className="pane-empty">{t('no_candidates')}</li>}
          {cands?.features.map(({ properties: c }) => <li key={c.candidate_id}>
            <button type="button" className={`cand-item ${c.candidate_id === selected ? 'selected' : ''}`} aria-pressed={c.candidate_id === selected}
              onClick={() => setSelected(c.candidate_id)}>
              <span className="cand-top"><strong>{c.candidate_id}</strong><ReviewState status={c.review_status} /></span>
              <span className="cand-sub">{ha(c.area_m2)} ha · {t(c.location === 'outside' ? 'mostly_outside' : 'mostly_inside')}</span>
            </button></li>)}
        </ul>
        {cand && <div className="cand-detail">
          <div className="metric-grid">
            <div className="metric"><span className="metric-label">{t('change_outside')}</span><strong className="metric-value">{ha(cand.outside_m2)} ha</strong></div>
            <div className="metric"><span className="metric-label">{t('change_inside')}</span><strong className="metric-value">{ha(cand.inside_m2)} ha</strong></div>
          </div>
          <div className="source-row"><span>{t('change_score')}</span><strong>{cand.change_score ?? '–'}</strong></div>
          <div className="source-row"><span>dBSI / dNDVI</span><span>{cand.mean_dbsi ?? '–'} / {cand.mean_dndvi ?? '–'}</span></div>
          <div className="uncertainty"><Info size={14} />{t('score_not_verdict')}</div>
          {cand.reviewed_by && <div className="muted">{t('reviewed_by')} {cand.reviewed_by}{cand.review_note ? ` · “${cand.review_note}”` : ''}</div>}
          <label className="note-field"><span>{t('review_note')}</span>
            <input value={note} onChange={(e) => setNote(e.target.value)} placeholder={t('review_note_hint')} /></label>
          <div className="review-actions">
            <button type="button" className="btn primary" onClick={() => review('accept')}><Check size={15} />{t('accept')}</button>
            <button type="button" className="btn" onClick={() => review('reject')}><X size={15} />{t('reject')}</button>
            <button type="button" className="btn ghost" onClick={() => review('reset')} title={t('reset_review')}><RotateCcw size={15} /></button>
          </div>
        </div>}
        <div className="panel-actions">
          <button className="btn" type="button" onClick={openCase} disabled={!leaseId || lease?.properties.simulated === false}
            title={lease?.properties.simulated === false ? t('real_lease_no_case') : undefined}><FileText size={15} />{t('open_case_now')}</button>
          {msg && <div className="action-msg" role="status">{msg}</div>}
        </div>
        <div className="disclaimer">{t('audit_disclaimer')}</div>
      </aside>
    </div>
  </section>;
}
