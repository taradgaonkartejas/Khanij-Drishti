import { useEffect, useMemo, useRef, useState } from 'react';
import * as Cesium from 'cesium';
import 'cesium/Build/Cesium/Widgets/widgets.css';
import { Box, Clock3, Gauge, Mountain, Pause, Play, Satellite, Scale } from 'lucide-react';
import type { FeatureCollection, Geometry, MultiPolygon, Polygon, Position } from 'geojson';
import { fileUrl, leaseApi, type CandidateProps, type ChangeRun, type Layer, type LeaseDetail, type LeaseProps, type Reconciliation } from '../api';
import { createGlobalTerrainProvider, createSatelliteImageryProvider, createThemeImageryProvider } from '../mapProviders';
import { useI18n } from '../i18n';
import { fmtT } from './ReconChart';
import { boundsOf } from './GeoCanvas';
import { SimTag } from './leaseShared';

type Fc<P> = FeatureCollection<Polygon | MultiPolygon, P>;

const rings = (g: Geometry | null | undefined): Position[][] =>
  !g ? [] : g.type === 'Polygon' ? [g.coordinates[0]] : g.type === 'MultiPolygon' ? g.coordinates.map((p) => p[0]) : [];
const toCart = (r: Position[]) => Cesium.Cartesian3.fromDegreesArray(r.flatMap(([x, y]) => [x, y]));
const css = (name: string, fallback: string) =>
  Cesium.Color.fromCssColorString(getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback);

/** S2 true-colour scenes with low cloud, oldest first. */
function s2Scenes(layers: Layer[]) {
  return layers.filter((l) => l.kind === 's2_truecolor' && l.bounds && l.acq_date && (l.cloud_pct ?? 0) < 20)
    .sort((a, b) => (a.acq_date! < b.acq_date! ? -1 : 1));
}

/** Semicircle quota gauge: the needle is cumulative removal against quota allowed to date; the words say the state. */
function QuotaGauge({ used, allowed, unc }: { used: number; allowed: number; unc: number }) {
  const { t } = useI18n();
  const share = allowed > 0 ? used / allowed : 0;
  const clamp = Math.min(share, 1.25) / 1.25;
  const a = Math.PI * (1 - clamp);
  const arc = (from: number, to: number) => {
    const p = (f: number) => { const ang = Math.PI * (1 - f / 1.25); return `${100 + 80 * Math.cos(ang)},${100 - 80 * Math.sin(ang)}`; };
    return `M${p(from)} A80,80 0 0 1 ${p(to)}`;
  };
  const state = share > 1 ? 'over' : share >= 0.9 ? 'approaching' : 'within';
  return <figure className="quota-gauge" aria-label={`${t('quota_used')} ${Math.round(share * 100)}%`}>
    <svg viewBox="0 0 200 118" role="img" aria-hidden>
      <path d={arc(0, 0.9)} className="g-within" />
      <path d={arc(0.9, 1)} className="g-near" />
      <path d={arc(1, 1.25)} className="g-over" />
      <line x1={100} y1={100} x2={100 + 70 * Math.cos(a)} y2={100 - 70 * Math.sin(a)} className="g-needle" />
      <circle cx={100} cy={100} r={5} className="g-hub" />
    </svg>
    <figcaption>
      <strong className="g-value">{Math.round(share * 100)}%</strong>
      <span className={`state-pill ${state === 'over' ? 'critical' : state === 'approaching' ? 'review' : 'ok'}`}>{t(`quota_${state}` as never)}</span>
      <span>{fmtT(used)} ± {fmtT(unc)} {t('of')} {fmtT(allowed)} {t('allowed_to_date')}</span>
    </figcaption>
  </figure>;
}

/** Flow F5: one lease in 3D — terrain, lease boundary, audit ring, detected change, imagery and removal over time. */
export default function LeaseTwin({ district, leaseId, onLease, theme, onOpen }: {
  district: string; leaseId: string | null; onLease: (id: string) => void; theme: 'light' | 'dark';
  onOpen: (view: 'recon' | 'change' | 'terrain') => void;
}) {
  const { t } = useI18n();
  const host = useRef<HTMLDivElement>(null);
  const viewerRef = useRef<Cesium.Viewer | null>(null);
  const baseRef = useRef<Cesium.ImageryLayer | null>(null);
  const sceneRef = useRef<Cesium.ImageryLayer | null>(null);
  const [ready, setReady] = useState(false);
  const [mapError, setMapError] = useState<string | null>(null);
  const [terrainNote, setTerrainNote] = useState<string | null>(null);
  const [leases, setLeases] = useState<Fc<LeaseProps> | null>(null);
  const [detail, setDetail] = useState<LeaseDetail | null>(null);
  const [cands, setCands] = useState<Fc<CandidateProps> | null>(null);
  const [run, setRun] = useState<ChangeRun | null>(null);
  const [layers, setLayers] = useState<Layer[]>([]);
  const [rec, setRec] = useState<Reconciliation | null>(null);
  const [idx, setIdx] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [basemap, setBasemap] = useState<'satellite' | 'theme'>('satellite');
  const [exaggeration, setExaggeration] = useState(3);

  useEffect(() => {
    leaseApi.leases({ district: district || undefined }).then((all) => {
      // Real leases have no connected dispatch records, so only simulated leases are reconciled.
      const fc = { ...all, features: all.features.filter((f) => f.properties.simulated) };
      setLeases(fc);
      if (!leaseId || !fc.features.some((f) => f.properties.lease_id === leaseId)) {
        if (fc.features[0]) onLease(fc.features[0].properties.lease_id);
      }
    }).catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [district]);

  useEffect(() => {
    let live = true;
    setDetail(null); setCands(null); setRun(null); setLayers([]); setRec(null);
    if (!leaseId) return;
    leaseApi.lease(leaseId).then((d) => {
      if (!live) return;
      setDetail(d);
      const aoi = d.lease.properties.aoi_id;
      leaseApi.allLayers(aoi).then((l) => live && setLayers(l)).catch(() => undefined);
      leaseApi.latestRun(aoi).then((r) => live && setRun(r)).catch(() => undefined);
    }).catch(() => undefined);
    leaseApi.candidates(leaseId).then((c) => live && setCands(c)).catch(() => live && setCands(null));
    leaseApi.reconciliation(leaseId).then((r) => {
      if (!live) return;
      setRec(r); setIdx(r.monthly.length - 1);
    }).catch(() => undefined);
    return () => { live = false; };
  }, [leaseId]);

  // Cumulative series to each month (the gauge and timeline read from these).
  const months = rec?.monthly ?? [];
  const cum = useMemo(() => {
    let m = 0, d = 0, a = 0, v = 0;
    return months.map((x) => {
      m += x.measured_t ?? 0; d += x.dispatched_t ?? 0; a += x.allowed_t;
      v += (x.measured_unc_t_1sigma ?? 0) ** 2;
      return { m, d, a, unc: Math.sqrt(v) };
    });
  }, [months]);
  const cur = months[idx];
  const monthEnd = cur ? `${cur.month}-31` : null;
  const scenes = useMemo(() => s2Scenes(layers), [layers]);
  const scene = useMemo(() => {
    if (!monthEnd) return scenes.at(-1) ?? null;
    const before = scenes.filter((s) => s.acq_date! <= monthEnd);
    return before.at(-1) ?? scenes[0] ?? null;
  }, [scenes, monthEnd]);
  const changeShown = !!(run && monthEnd && run.after_date <= monthEnd);
  const maxQuarter = Math.max(1, ...months.map((x) => x.measured_t ?? 0));

  // Viewer: 3D globe on open elevation tiles; falls back to a flat globe if terrain cannot load.
  useEffect(() => {
    if (!host.current) return;
    let viewer: Cesium.Viewer;
    try {
      viewer = new Cesium.Viewer(host.current, {
        animation: false, baseLayerPicker: false, baseLayer: false, fullscreenButton: false, geocoder: false,
        homeButton: false, infoBox: false, navigationHelpButton: false, sceneModePicker: false, selectionIndicator: false,
        timeline: false, requestRenderMode: true,
      });
    } catch (e) {
      setMapError(e instanceof Error ? e.message : 'The 3D view could not start.');
      return;
    }
    viewerRef.current = viewer;
    viewer.resolutionScale = Math.min(window.devicePixelRatio || 1, 1.5);
    viewer.scene.globe.depthTestAgainstTerrain = true;
    createGlobalTerrainProvider().then((tp) => { if (!viewer.isDestroyed()) { viewer.terrainProvider = tp; viewer.scene.requestRender(); } })
      .catch(() => setTerrainNote('flat'));
    const lost = (ev: Event) => { ev.preventDefault(); setMapError(t('webgl_lost')); };
    viewer.scene.canvas.addEventListener('webglcontextlost', lost);
    const ro = new ResizeObserver(() => { viewer.resize(); viewer.scene.requestRender(); });
    ro.observe(host.current);
    setReady(true);
    return () => {
      ro.disconnect(); viewer.scene.canvas.removeEventListener('webglcontextlost', lost);
      if (!viewer.isDestroyed()) viewer.destroy();
      viewerRef.current = null; setReady(false);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const v = viewerRef.current; if (!v || v.isDestroyed()) return;
    if (baseRef.current) v.imageryLayers.remove(baseRef.current, true);
    const bg = Cesium.Color.fromCssColorString(theme === 'dark' ? '#101214' : '#dfe7e3');
    v.scene.backgroundColor = bg; v.scene.globe.baseColor = bg;
    baseRef.current = v.imageryLayers.addImageryProvider(basemap === 'satellite' ? createSatelliteImageryProvider() : createThemeImageryProvider(theme), 0);
    v.scene.requestRender();
  }, [ready, theme, basemap]);

  useEffect(() => {
    const v = viewerRef.current; if (!v || v.isDestroyed()) return;
    v.scene.verticalExaggeration = exaggeration;
    v.scene.requestRender();
  }, [ready, exaggeration]);

  // The Sentinel-2 scene for the selected month, draped on the terrain.
  useEffect(() => {
    const v = viewerRef.current; if (!v || v.isDestroyed()) return;
    let live = true;
    if (sceneRef.current) { v.imageryLayers.remove(sceneRef.current, true); sceneRef.current = null; }
    if (scene?.bounds) {
      const layer = Cesium.ImageryLayer.fromProviderAsync(
        Cesium.SingleTileImageryProvider.fromUrl(fileUrl(scene.url), { rectangle: Cesium.Rectangle.fromDegrees(...scene.bounds) }), {});
      layer.alpha = 0.95;
      if (live) { v.imageryLayers.add(layer); sceneRef.current = layer; }
      layer.readyEvent.addEventListener(() => v.scene.requestRender());
    }
    v.scene.requestRender();
    return () => { live = false; };
  }, [ready, scene?.layer_id]); // eslint-disable-line react-hooks/exhaustive-deps

  // Lease boundary, audit ring and detected change, clamped to the ground.
  useEffect(() => {
    const v = viewerRef.current; if (!v || v.isDestroyed() || !detail) return;
    v.entities.removeAll();
    const leaseC = css('--lease-line', '#176B62');
    for (const r of rings(detail.lease.geometry)) {
      v.entities.add({ polyline: { positions: toCart(r), width: 3.5, clampToGround: true, material: leaseC } });
      v.entities.add({ polygon: { hierarchy: toCart(r), material: leaseC.withAlpha(0.08), classificationType: Cesium.ClassificationType.TERRAIN } });
    }
    for (const r of rings(detail.audit_buffer.geometry)) {
      v.entities.add({ polyline: { positions: toCart(r), width: 2, clampToGround: true,
        material: new Cesium.PolylineDashMaterialProperty({ color: Cesium.Color.WHITE.withAlpha(0.85), dashLength: 14 }) } });
    }
    if (changeShown && cands) {
      const out = css('--destructive', '#C74646'), inn = css('--info', '#3978B8');
      cands.features.forEach((f) => rings(f.geometry).forEach((r) => {
        const c = f.properties.location === 'outside' ? out : inn;
        v.entities.add({ polygon: { hierarchy: toCart(r), material: c.withAlpha(0.5), classificationType: Cesium.ClassificationType.TERRAIN } });
        v.entities.add({ polyline: { positions: toCart(r), width: 2, clampToGround: true, material: c } });
      }));
    }
    v.scene.requestRender();
  }, [ready, detail, cands, changeShown, theme]);

  // Fly to the lease once per lease, tilted so relief reads.
  useEffect(() => {
    const v = viewerRef.current; if (!v || v.isDestroyed() || !detail) return;
    const b = boundsOf([detail.audit_buffer.geometry], 0.25);
    if (!b) return;
    const [w, s, e, n] = b;
    const cx = (w + e) / 2, cy = (s + n) / 2;
    const span = Math.max((e - w) * 111320 * Math.cos(cy * Math.PI / 180), (n - s) * 111320);
    v.camera.flyTo({
      destination: Cesium.Cartesian3.fromDegrees(cx, cy - (n - s) * 1.15, span * 0.9),
      orientation: { heading: 0, pitch: Cesium.Math.toRadians(-38), roll: 0 }, duration: 1.2,
    });
  }, [ready, detail]);

  useEffect(() => {
    if (!playing || !months.length) return;
    const h = window.setInterval(() => setIdx((i) => {
      if (i >= months.length - 1) { setPlaying(false); return i; }
      return i + 1;
    }), 900);
    return () => window.clearInterval(h);
  }, [playing, months.length]);

  const props = detail?.lease.properties;
  const c = cum[idx];
  const quarterSurvey = cur && cur.measured_t != null ? cur : null;

  return <section className="screen-page">
    <header className="screen-heading">
      <div>
        <div className="eyebrow">{t('flow_f5')} · {district || t('all_districts')}</div>
        <h1>{t('twin_title')}</h1>
        <p>{t('twin_description')}</p>
      </div>
      <div className="screen-heading-meta">
        <label className="inline-select"><span>{t('lease')}</span>
          <select value={leaseId ?? ''} onChange={(e) => onLease(e.target.value)}>
            {leases?.features.map((f) => <option key={f.properties.lease_id} value={f.properties.lease_id}>
              {f.properties.lease_id} · {f.properties.mineral}</option>)}
          </select>
        </label>
      </div>
    </header>

    <div className="two-pane twin-layout">
      <div className="pane twin-main">
        <div className="twin-stage">
          <div ref={host} className="twin-canvas" aria-label={`${t('twin_title')} ${leaseId ?? ''}`} role="img" />
          {mapError && <div className="twin-error" role="alert">{mapError}</div>}
          <div className="twin-tools" role="toolbar" aria-label={t('map_display_controls')}>
            <div className="seg">
              <button type="button" className={basemap === 'satellite' ? 'on' : ''} aria-pressed={basemap === 'satellite'} onClick={() => setBasemap('satellite')}>{t('basemap_satellite')}</button>
              <button type="button" className={basemap === 'theme' ? 'on' : ''} aria-pressed={basemap === 'theme'} onClick={() => setBasemap('theme')}>{t('basemap_theme')}</button>
            </div>
            <label className="twin-exag"><Mountain size={13} />{t('relief')} ×{exaggeration}
              <input type="range" min={1} max={6} step={1} value={exaggeration} onChange={(e) => setExaggeration(+e.target.value)} />
            </label>
          </div>
          <div className="twin-legend geo-legend" aria-label={t('map_legend')}>
            <span><i className="lg-lease" />{t('lease_boundary')} <SimTag /></span>
            <span><i className="lg-ring" />{t('audit_ring')}</span>
            <span><i className="lg-out" />{t('change_outside')}</span>
            <span><i className="lg-in" />{t('change_inside')}</span>
          </div>
          <div className="twin-scene-chip"><Satellite size={13} />{scene ? `Sentinel-2 ${scene.acq_date}` : t('no_scene')}
            {!changeShown && run && <span className="muted"> · {t('change_from')} {run.after_date}</span>}</div>
        </div>

        <div className="twin-timeline">
          <div className="twin-tl-head">
            <button type="button" className="btn ghost sm" onClick={() => { if (idx >= months.length - 1) setIdx(0); setPlaying((p) => !p); }}
              aria-label={playing ? t('pause') : t('play')}>{playing ? <Pause size={14} /> : <Play size={14} />}</button>
            <strong><Clock3 size={13} /> {cur?.month ?? '–'}</strong>
            <span className="muted">{t('timeline_note')}</span>
          </div>
          <div className="twin-bars" aria-hidden>
            {months.map((m, i) => {
              const h = m.measured_t != null ? Math.max(6, (m.measured_t / maxQuarter) * 100) : 0;
              const hasScene = scenes.some((s) => s.acq_date!.slice(0, 7) === m.month);
              return <button type="button" tabIndex={-1} key={m.month} className={`twin-bar ${i === idx ? 'on' : ''} ${i > idx ? 'future' : ''} ${m.after_expiry ? 'expired' : ''}`}
                onClick={() => setIdx(i)} title={`${m.month}${m.measured_t != null ? ` · ${fmtT(m.measured_t)}` : ''}`}>
                {h > 0 && <span className="bar" style={{ height: `${h}%` }} />}
                {hasScene && <span className="scene-dot" />}
              </button>;
            })}
          </div>
          <input type="range" className="twin-slider" min={0} max={Math.max(0, months.length - 1)} value={idx}
            onChange={(e) => { setPlaying(false); setIdx(+e.target.value); }} aria-label={t('timeline_month')}
            aria-valuetext={cur?.month} />
          <div className="twin-tl-legend muted"><span><i className="k-bar" />{t('survey_quarter')}</span><span><i className="k-dot" />{t('s2_scene')}</span>
            <span><i className="k-exp" />{t('after_expiry')}</span></div>
        </div>
      </div>

      <div className="pane detail-pane twin-side">
        {!props || !rec || !c ? <div className="pane-empty">{t('loading')}</div> : <>
          <div>
            <div className="section-label">{props.lease_id}</div>
            <h2 className="halt-lease">{props.lessee} <SimTag /></h2>
            <div className="muted">{props.mineral} · {props.area_ha?.toLocaleString('en-IN', { maximumFractionDigits: 1 })} ha · {t('valid')} {props.valid_from} → {props.valid_to}</div>
          </div>
          <div>
            <div className="section-label"><Gauge size={12} /> {t('quota_used')} · {rec.period.start} → {cur!.month}</div>
            <QuotaGauge used={Math.max(c.m, c.d)} allowed={c.a} unc={c.unc} />
          </div>
          <div className="metric-grid">
            <div className="metric"><span className="metric-label">{t('series_measured')}</span><span className="metric-value">{fmtT(c.m)}</span>
              <span className="uncertainty">± {fmtT(c.unc)} (1σ)</span></div>
            <div className="metric"><span className="metric-label">{t('series_dispatched')}</span><span className="metric-value">{fmtT(c.d)}</span>
              <span className="metric-foot">{t('to_date')}</span></div>
            <div className="metric"><span className="metric-label">{t('gap_unaccounted_removal')}</span><span className="metric-value">{fmtT(Math.max(0, c.m - c.d))}</span>
              <span className="metric-foot">{t('measured_minus_dispatched')}</span></div>
            <div className="metric"><span className="metric-label"><Box size={11} /> {t('this_quarter')}</span>
              <span className="metric-value">{quarterSurvey ? fmtT(quarterSurvey.measured_t) : '–'}</span>
              <span className="metric-foot">{quarterSurvey ? `± ${fmtT(quarterSurvey.measured_unc_t_1sigma)} · ${t('survey')}` : t('no_survey_month')}</span></div>
          </div>
          {cur?.after_expiry && <div className="flag-chip critical"><Clock3 size={13} />{t('flag_activity_after_lease_expiry')}</div>}
          <div className="panel-actions">
            <button type="button" className="btn ghost" onClick={() => onOpen('recon')}><Scale size={14} />{t('nav_reconciliation')}</button>
            <button type="button" className="btn ghost" onClick={() => onOpen('change')}><Satellite size={14} />{t('nav_change_review')}</button>
            <button type="button" className="btn ghost" onClick={() => onOpen('terrain')}><Mountain size={14} />{t('terrain_evidence')}</button>
          </div>
          <p className="disclaimer">{t('twin_disclaimer')}{terrainNote ? ` ${t('twin_flat')}` : ''}</p>
        </>}
      </div>
    </div>
  </section>;
}
