import { useEffect, useMemo, useState } from 'react';
import { Info, Layers, Satellite } from 'lucide-react';
import type { FeatureCollection, MultiPolygon, Polygon, Position } from 'geojson';
import { beforeAfterApi, type BeforeAfterSite, type CandidateProps } from '../api';
import { SwipeMap, type SwipeBasemap } from './SwipeMap';
import { useI18n } from '../i18n';

type Mode = 'photo' | 'infrared' | 'ground' | 'liss' | 'emit';
const VB = 1000;

/** Lon/lat to the image's 0..1000 box (the images are north-up and cover `bounds` exactly). */
function pathOf(g: Polygon | MultiPolygon, b: BeforeAfterSite['bounds']): string {
  const [w, s, e, n] = b;
  const ring = (r: Position[]) => r.map(([x, y], i) => `${i ? 'L' : 'M'}${((x - w) / (e - w)) * VB},${((n - y) / (n - s)) * VB}`).join('') + 'Z';
  const polys = g.type === 'Polygon' ? [g.coordinates] : g.coordinates;
  return polys.map((p) => p.map(ring).join('')).join('');
}

/** Before/after evidence for one lease: photo, infrared and ground-type views with a swipe, the dug outlines
 *  (outside the lease solid red, inside dashed blue) and the hectares. "After" images are often SIMULATED. */
export default function GroundPanel({ leaseId, theme = 'light', compact = false }: { leaseId: string; theme?: 'light' | 'dark'; compact?: boolean }) {
  const { t } = useI18n();
  const [site, setSite] = useState<BeforeAfterSite | null | undefined>(undefined);
  const [mode, setMode] = useState<Mode>('photo');
  const [split, setSplit] = useState(50);
  const [basemap, setBasemap] = useState<SwipeBasemap>('satellite');
  const [mapFailed, setMapFailed] = useState(false);
  const [emitDepth, setEmitDepth] = useState(false);

  useEffect(() => {
    setSite(undefined);
    beforeAfterApi.forLease(leaseId).then(setSite).catch(() => setSite(null));
  }, [leaseId]);
  useEffect(() => {
    if (site && ((!site.hyper && (mode === 'infrared' || mode === 'ground')) || (!site.liss && mode === 'liss') || (!site.emit && mode === 'emit'))) setMode('photo');
  }, [site, mode]);

  const shapes = useMemo(() => site ? {
    lease: site.lease?.geometry ? pathOf(site.lease.geometry, site.bounds) : null,
    dug: site.digging.map((d, i) => ({ i, outside: d.outside_ha > 0, d: pathOf(d.geometry, site.bounds), ha: d.area_ha })),
    vehicles: (site.vehicles ?? []).map((v, i) => ({ i, type: v.type, d: pathOf(v.geometry, site.bounds) })),
    // Dug patches in the shape the map's candidate layer draws: outside solid red, inside dashed blue.
    cands: {
      type: 'FeatureCollection',
      features: site.digging.map((d, i) => ({ type: 'Feature', geometry: d.geometry, properties: {
        job_id: 'before_after', candidate_id: `dug${i}`, area_m2: d.area_ha * 1e4, change_score: null, mean_dbsi: null,
        mean_dndvi: null, review_status: d.outside_ha > 0 ? 'open' : 'needs_review', reviewed_by: null, reviewed_at: null,
        review_note: null, inside_m2: (d.area_ha - d.outside_ha) * 1e4, outside_m2: d.outside_ha * 1e4,
        location: d.outside_ha > 0 ? 'outside' : 'inside' } as CandidateProps })),
    } as FeatureCollection<Polygon | MultiPolygon, CandidateProps>,
  } : null, [site]);

  if (site === undefined) return <div className="pane-empty">{t('loading')}</div>;
  if (site === null || !shapes) return <div className="pane-empty">{t('ground_none')}</div>;

  const src = (side: 'before' | 'after') => beforeAfterApi.fileUrl(
    mode === 'photo' ? site[side].url : mode === 'liss' ? site.liss?.[side].url ?? null
      : mode === 'emit' ? (emitDepth ? site.emit?.[side].minerals_url : site.emit?.[side].url) ?? null
      : mode === 'infrared' ? site.hyper?.infrared[side] ?? null : site.hyper?.ground[side] ?? null);
  const pair = mode === 'liss' && site.liss ? site.liss : mode === 'emit' && site.emit ? site.emit : site;
  const off = (m: Mode) => (m === 'liss' ? !site.liss : m === 'emit' ? !site.emit : m !== 'photo' && !site.hyper);
  const total = site.digging.reduce((a, d) => a + d.area_ha, 0);
  const outside = site.digging.reduce((a, d) => a + d.outside_ha, 0);
  const f1 = (v: number) => v.toLocaleString('en-IN', { maximumFractionDigits: 1 });
  const dateOf = (side: 'before' | 'after') => pair[side].date ?? t('ground_date_simulated');

  return <div className={`ground-panel ${compact ? 'compact' : ''}`}>
    <main className="pane map-pane swipe-pane" aria-label={t('before_after')}>
      <div className="swipe-toolbar">
        <div className="seg" role="radiogroup" aria-label={t('ground_view')}>
          {(['photo', 'infrared', 'ground', 'liss', 'emit'] as Mode[]).filter((m) => (m !== 'liss' || site.liss) && (m !== 'emit' || site.emit)).map((m) => <button key={m} type="button" role="radio" aria-checked={mode === m}
            className={mode === m ? 'on' : ''} disabled={off(m)} onClick={() => setMode(m)}
            title={off(m) ? t('ground_hyper_only') : undefined}>{t(`ground_mode_${m}` as never)}</button>)}
        </div>
        {!mapFailed && <div className="seg" role="group" aria-label={t('basemap_satellite')}>
          {(['satellite', 'theme'] as SwipeBasemap[]).map((b) => <button key={b} type="button" className={basemap === b ? 'on' : ''}
            aria-pressed={basemap === b} onClick={() => setBasemap(b)}>{t(b === 'theme' ? 'basemap_theme' : 'basemap_satellite')}</button>)}
        </div>}
        <span className="swipe-dates"><Satellite size={14} />{t('before')} <b>{dateOf('before')}</b>
          {'simulated' in pair.before && pair.before.simulated ? <em className="tag sim">{t('simulated')}</em> : <em className="tag real">{t('ground_real_image')}</em>}
          · {t('after')} <b>{dateOf('after')}</b>
          {'simulated' in pair.after && pair.after.simulated ? <em className="tag sim">{t('simulated')}</em> : <em className="tag real">{t('ground_real_image')}</em>}</span>
      </div>
      {!mapFailed ? <div className="swipe-stage">
        <SwipeMap theme={theme} basemap={basemap} bounds={site.bounds}
          before={src('before') ? { url: src('before')!, bounds: site.bounds } : null}
          after={src('after') ? { url: src('after')!, bounds: site.bounds } : null}
          mask={null} showMask={false} lease={site.lease?.geometry ?? null} ring={null} candidates={shapes.cands}
          selected={null} onSelect={() => {}} split={split} onSplit={setSplit}
          beforeLabel={`${t('before')} ${dateOf('before')}`} afterLabel={`${t('after')} ${dateOf('after')}`}
          onFail={() => setMapFailed(true)} />
      </div> : <><div className="ground-stage">
        <div className="ground-frame">
          <img className="ground-img" src={src('after') ?? ''} alt={`${t('after')} · ${t(`ground_mode_${mode}` as never)}`} />
          <img className="ground-img" src={src('before') ?? ''} alt={`${t('before')} · ${t(`ground_mode_${mode}` as never)}`}
            style={{ clipPath: `inset(0 ${100 - split}% 0 0)` }} />
          <svg className="ground-svg" viewBox={`0 0 ${VB} ${VB}`} preserveAspectRatio="none" aria-hidden="true">
            {shapes.lease && <path className="geo-lease ground-lease" d={shapes.lease} />}
            {shapes.dug.map((p) => <path key={p.i} className={`geo-cand ${p.outside ? 'outside' : 'inside needs_review'}`} d={p.d} />)}
            {shapes.vehicles.map((v) => <path key={v.i} className="ground-vehicle" d={v.d} />)}
            <line className="swipe-line" x1={split * VB / 100} x2={split * VB / 100} y1={0} y2={VB} />
          </svg>
          <span className="swipe-label left">{t('before')}</span>
          <span className="swipe-label right">{t('after')}</span>
        </div>
      </div>
      <label className="swipe-slider"><span className="visually-hidden">{t('swipe')}</span>
        <input type="range" min={0} max={100} value={split} onChange={(e) => setSplit(+e.target.value)} aria-label={t('swipe')} /></label></>}
    </main>
    <aside className="pane ground-side" aria-label={t('ground_summary')}>
      <div className="ground-figures">
        <div><span className="eyebrow">{t('ground_dug_total')}</span><strong>{f1(total)} ha</strong></div>
        <div><span className="eyebrow">{t('ground_dug_outside')}</span><strong>{f1(outside)} ha</strong></div>
        <div><span className="eyebrow">{t('ground_dug_inside')}</span><strong>{f1(total - outside)} ha</strong></div>
        {site.vehicles?.length > 0 && <div><span className="eyebrow">{t('ground_vehicles')}</span><strong>{site.vehicles.length}</strong></div>}
      </div>
      <div className="geo-legend ground-legend">
        <span><i className="lg-lease" />{t('lease_boundary')}</span>
        <span><i className="lg-out" />{t('ground_outside_patch')}</span>
        <span><i className="lg-in" />{t('ground_inside_patch')}</span>
        {site.vehicles?.length > 0 && <span><i className="lg-vehicle" />{t('ground_vehicle')}</span>}
      </div>
      {mode === 'ground' && site.hyper && <div className="ground-kinds" role="list" aria-label={t('ground_kinds')}>
        <span className="eyebrow"><Layers size={12} /> {t('ground_kinds')}</span>
        {site.hyper.kinds.map((k, i) => <span key={k} role="listitem"><i style={{ background: site.hyper!.colours[i] }} />{t(`ground_kind_${k}` as never) || k}</span>)}
      </div>}
      {mode === 'infrared' && <p className="muted small">{t('ground_infrared_hint')}</p>}
      {mode === 'liss' && <p className="muted small">{t('ground_liss_hint')}</p>}
      {mode === 'emit' && site.emit && <EmitSummary emit={site.emit} depth={emitDepth} onDepth={setEmitDepth} />}
      {mode !== 'emit' && <><p className="muted small">{site.bands > 3 ? `${site.bands} ${t('ground_bands')} · ` : ''}{site.pixel_m} m {t('ground_px')}</p>
      <p className="muted small">{site.source}</p></>}
      {(site.after.simulated || site.before.simulated) && <div className="sample-notice" role="note"><Info size={16} />
        <span>{site.showcase ? t('ground_showcase_note') : t('ground_sim_note')}</span></div>}
      {!site.after.simulated && !site.before.simulated && site.before.sensor && site.after.sensor
        && site.before.sensor !== site.after.sensor && <div className="sample-notice real" role="note"><Info size={16} />
        <span>{t('ground_real_note')}</span></div>}
    </aside>
  </div>;
}


/** EMIT mineral screening: class legend with hectares before and after, and the band-depth view switch. */
function EmitSummary({ emit, depth, onDepth }: { emit: NonNullable<BeforeAfterSite['emit']>; depth: boolean; onDepth: (v: boolean) => void }) {
  const { t } = useI18n();
  const f1 = (v: number) => v.toLocaleString('en-IN', { maximumFractionDigits: 1 });
  return <div className="emit-summary">
    <div className="seg" role="radiogroup" aria-label={t('emit_view')}>
      <button type="button" role="radio" aria-checked={!depth} className={!depth ? 'on' : ''} onClick={() => onDepth(false)}>{t('emit_classes')}</button>
      <button type="button" role="radio" aria-checked={depth} className={depth ? 'on' : ''} onClick={() => onDepth(true)}>{t('emit_depth')}</button>
    </div>
    <div className="ground-figures">
      <div><span className="eyebrow">{t('emit_newly_exposed')}</span><strong>{f1(emit.newly_exposed_ha)} ha</strong></div>
    </div>
    {depth ? <p className="muted small">{t('emit_depth_hint')}</p> : <table className="emit-table">
      <caption className="visually-hidden">{t('emit_classes')}</caption>
      <thead><tr><th scope="col">{t('emit_class')}</th><th scope="col">{t('before')}</th><th scope="col">{t('after')}</th></tr></thead>
      <tbody>{emit.classes.map((c) => <tr key={c.key}>
        <th scope="row"><i className="emit-swatch" style={{ background: c.color }} />{t(`emit_class_${c.key}` as never) || c.label}</th>
        <td>{f1(emit.area_ha.before[c.key] ?? 0)} ha</td><td>{f1(emit.area_ha.after[c.key] ?? 0)} ha</td></tr>)}</tbody>
    </table>}
    <p className="muted small">{t('emit_hint')}</p>
    <p className="muted small">{emit.sensor} · {emit.credit}</p>
  </div>;
}
