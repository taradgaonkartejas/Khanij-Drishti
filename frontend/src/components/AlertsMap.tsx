import { useEffect, useMemo, useRef, useState } from 'react';
import * as Cesium from 'cesium';
import 'cesium/Build/Cesium/Widgets/widgets.css';
import { AlertTriangle, CircleDot, Clock3, FolderOpen, GitCompareArrows, Mountain, Moon, Satellite, X } from 'lucide-react';
import type { Feature, FeatureCollection, Geometry, MultiPolygon, Point, Polygon, Position } from 'geojson';
import { api, fileUrl, leaseApi, type AlertProps, type AuditResult, type CandidateProps, type Layer, type LeaseProps, type LeaseRisk, type OsmMineProps, type ReferenceLeaseProps } from '../api';
import { createSatelliteImageryProvider, createThemeImageryProvider } from '../mapProviders';
import { fmtCrore, fmtInt } from '../format';
import { useI18n } from '../i18n';
import { boundsOf } from './GeoCanvas';
import { LeaseTag, ReviewState, RiskBadge, SimTag, SourceFilter, ha, matchesSource, validity, type Source } from './leaseShared';

type Fc<G extends Geometry, P> = FeatureCollection<G, P>;
type ChangeAlert = {
  kind: 'change'; key: string; lease_id: string; candidate_id: string; location: 'inside' | 'outside'; area_m2: number;
  score: number | null; review_status: string; at: Position; before: string | null; after: string | null; job_id: string | null;
};
type LegacyAlert = { kind: 'legacy'; key: string; p: AlertProps; at: Position };
export type MapAlert = ChangeAlert | LegacyAlert;
const AI_KINDS = ['m1_mine_probability', 'm2_change', 'm3_riverbed_score'] as const;
type AiKind = typeof AI_KINDS[number];

const rings = (g: Geometry | null | undefined): Position[][] =>
  !g ? [] : g.type === 'Polygon' ? [g.coordinates[0]] : g.type === 'MultiPolygon' ? g.coordinates.map((p) => p[0]) : [];
const cart = (r: Position[]) => Cesium.Cartesian3.fromDegreesArray(r.flatMap(([x, y]) => [x, y]));
const cssColor = (name: string, fallback: string) =>
  Cesium.Color.fromCssColorString(getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback);
/** Outline error of a mapped patch: about half a 10 m pixel along the whole edge (square-patch approximation). */
const areaUnc = (a: number) => 4 * Math.sqrt(Math.max(a, 0)) * 5;

/** Flow F3 workspace: change alerts (and earlier sand alerts) on the lease map, with a popup and a details panel. */
export default function AlertsMap({ district, theme, officer, onLease, onOpen }: {
  district: string; theme: 'light' | 'dark'; officer: string; onLease: (id: string) => void;
  onOpen: (view: 'change' | 'terrain' | 'cases') => void;
}) {
  const { t } = useI18n();
  const host = useRef<HTMLDivElement>(null);
  const popRef = useRef<HTMLDivElement>(null);
  const viewerRef = useRef<Cesium.Viewer | null>(null);
  const baseRef = useRef<Cesium.ImageryLayer | null>(null);
  const aiRef = useRef<Cesium.ImageryLayer | null>(null);
  const [ready, setReady] = useState(false);
  const [sites, setSites] = useState<string[]>([]);
  const [aiSite, setAiSite] = useState('');
  const [aiKind, setAiKind] = useState<AiKind>('m1_mine_probability');
  const [aiLayers, setAiLayers] = useState<Layer[]>([]);
  const [mapError, setMapError] = useState<string | null>(null);
  const [basemap, setBasemap] = useState<'theme' | 'satellite'>('satellite');
  const [leases, setLeases] = useState<Fc<Polygon | MultiPolygon, LeaseProps> | null>(null);
  const [buffers, setBuffers] = useState<Record<string, Geometry>>({});
  const [refLeases, setRefLeases] = useState<Fc<Polygon | MultiPolygon, ReferenceLeaseProps> | null>(null);
  const [osm, setOsm] = useState<(Fc<Polygon | MultiPolygon, OsmMineProps> & { dates: string[] }) | null>(null);
  const [risk, setRisk] = useState<Record<string, LeaseRisk>>({});
  const [audit, setAudit] = useState<AuditResult | null>(null);
  const [cands, setCands] = useState<Feature<Polygon | MultiPolygon, CandidateProps>[]>([]);
  const [legacy, setLegacy] = useState<Fc<Point, AlertProps> | null>(null);
  const [filter, setFilter] = useState<'all' | 'outside' | 'legacy'>('all');
  const [source, setSource] = useState<Source>('all');
  const [sel, setSel] = useState<string | null>(null);
  const [popup, setPopup] = useState(true);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const selectRef = useRef<(k: string) => void>(() => undefined);

  useEffect(() => {
    let live = true;
    const d = district || undefined;
    setSel(null); setCands([]); setBuffers({});
    Promise.all([leaseApi.leases({ district: d }), leaseApi.risk(d), leaseApi.audit(d), api.alerts({ district: d })])
      .then(([l, r, a, al]) => {
        if (!live) return;
        setLeases(l); setRisk(Object.fromEntries(r.leases.map((x) => [x.lease_id, x]))); setAudit(a); setLegacy(al);
        l.features.forEach((f) => leaseApi.lease(f.properties.lease_id)
          .then((dt) => live && setBuffers((b) => ({ ...b, [f.properties.lease_id]: dt.audit_buffer.geometry }))).catch(() => undefined));
        a.leases.filter((x) => x.candidates.length).forEach((x) => leaseApi.candidates(x.lease_id)
          .then((fc) => live && setCands((c) => [...c.filter((k) => !fc.features.some((n) => n.properties.candidate_id === k.properties.candidate_id && k.properties.job_id === n.properties.job_id)), ...fc.features]))
          .catch(() => undefined));
      }).catch((e) => live && setError(String(e)));
    leaseApi.referenceLeases(d).then((fc) => live && setRefLeases(fc)).catch(() => live && setRefLeases(null));
    leaseApi.osmMines(d).then((fc) => live && setOsm(fc)).catch(() => live && setOsm(null));
    return () => { live = false; };
  }, [district]);

  const alerts: MapAlert[] = useMemo(() => {
    const out: MapAlert[] = [];
    for (const row of audit?.leases ?? []) for (const c of row.candidates) {
      out.push({ kind: 'change', key: `c:${row.lease_id}:${c.candidate_id}`, lease_id: row.lease_id, candidate_id: c.candidate_id,
        location: c.outside_m2 > 0 ? 'outside' : 'inside', area_m2: c.inside_m2 + c.outside_m2, score: c.change_score,
        review_status: c.review_status, at: c.centroid.coordinates, before: row.before_date, after: row.after_date, job_id: row.job_id });
    }
    out.sort((a, b) => (a.kind === 'change' && b.kind === 'change'
      ? (a.location === b.location ? b.area_m2 - a.area_m2 : a.location === 'outside' ? -1 : 1) : 0));
    for (const f of legacy?.features ?? []) out.push({ kind: 'legacy', key: `a:${f.properties.alert_id}`, p: f.properties, at: f.geometry.coordinates });
    return out;
  }, [audit, legacy]);
  const simOf = (a: MapAlert) => a.kind === 'legacy' ? a.p.simulated !== false : leases?.features.find((f) => f.properties.lease_id === a.lease_id)?.properties.simulated !== false;
  const shown = alerts.filter((a) => (filter === 'all' || (filter === 'legacy' ? a.kind === 'legacy' : a.kind === 'change' && a.location === 'outside'))
    && matchesSource(source, simOf(a)));
  const cur = alerts.find((a) => a.key === sel) ?? null;
  selectRef.current = (k: string) => { setSel(k); setPopup(true); setMsg(null); };

  // Viewer (2D, web-mercator) with click-to-select.
  useEffect(() => {
    if (!host.current) return;
    let viewer: Cesium.Viewer;
    try {
      viewer = new Cesium.Viewer(host.current, {
        animation: false, baseLayerPicker: false, baseLayer: false, fullscreenButton: false, geocoder: false,
        homeButton: false, infoBox: false, navigationHelpButton: false, sceneModePicker: false, selectionIndicator: false,
        timeline: false, skyBox: false, skyAtmosphere: false, requestRenderMode: true,
        sceneMode: Cesium.SceneMode.SCENE2D, mapProjection: new Cesium.WebMercatorProjection(),
      });
    } catch (e) { setMapError(e instanceof Error ? e.message : 'Map could not start'); return; }
    viewerRef.current = viewer;
    viewer.resolutionScale = Math.min(window.devicePixelRatio || 1, 1.5);
    const click = new Cesium.ScreenSpaceEventHandler(viewer.scene.canvas);
    click.setInputAction((m: { position: Cesium.Cartesian2 }) => {
      const id = viewer.scene.pick(m.position)?.id?.id;
      if (typeof id === 'string' && (id.startsWith('c:') || id.startsWith('a:'))) selectRef.current(id.split('#')[0]);
    }, Cesium.ScreenSpaceEventType.LEFT_CLICK);
    // Keep the popup pinned to the selected alert as the map moves.
    const pin = () => {
      const el = popRef.current; if (!el) return;
      const at = el.dataset.at?.split(',').map(Number);
      if (!at || at.length < 2) return;
      const p = Cesium.SceneTransforms.worldToWindowCoordinates(viewer.scene, Cesium.Cartesian3.fromDegrees(at[0], at[1]));
      if (p) { el.style.left = `${p.x}px`; el.style.top = `${p.y}px`; el.style.visibility = 'visible'; }
    };
    viewer.scene.postRender.addEventListener(pin);
    const ro = new ResizeObserver(() => { viewer.resize(); viewer.scene.requestRender(); });
    ro.observe(host.current);
    setReady(true);
    return () => { ro.disconnect(); click.destroy(); if (!viewer.isDestroyed()) viewer.destroy(); viewerRef.current = null; setReady(false); };
  }, []);

  useEffect(() => {
    const v = viewerRef.current; if (!v || v.isDestroyed()) return;
    if (baseRef.current) v.imageryLayers.remove(baseRef.current, true);
    const bg = Cesium.Color.fromCssColorString(theme === 'dark' ? '#101214' : '#e9efeb');
    v.scene.backgroundColor = bg; v.scene.globe.baseColor = bg;
    baseRef.current = v.imageryLayers.addImageryProvider(basemap === 'satellite' ? createSatelliteImageryProvider() : createThemeImageryProvider(theme), 0);
    v.scene.requestRender();
  }, [ready, theme, basemap]);

  // AI model maps (M1 mines, M2 new footprint, M3 river sand) for one site, draped on the basemap.
  useEffect(() => { api.aois().then((fc) => setSites(fc.features.map((f) => f.properties.aoi_id).sort())).catch(() => undefined); }, []);
  useEffect(() => {
    let live = true;
    setAiLayers([]);
    if (aiSite) api.layers(aiSite).then((l) => live && setAiLayers(l.filter((x) => x.layer_id.includes(':ai:') && x.bounds))).catch((e) => live && setError(String(e)));
    return () => { live = false; };
  }, [aiSite]);
  const aiLayer = aiLayers.filter((l) => l.kind === aiKind).sort((a, b) => (a.acq_date ?? '').localeCompare(b.acq_date ?? '')).at(-1) ?? null;
  useEffect(() => {
    const v = viewerRef.current; if (!v || v.isDestroyed()) return;
    if (aiRef.current) { v.imageryLayers.remove(aiRef.current, true); aiRef.current = null; }
    if (aiLayer?.bounds) {
      const layer = Cesium.ImageryLayer.fromProviderAsync(
        Cesium.SingleTileImageryProvider.fromUrl(fileUrl(aiLayer.url), { rectangle: Cesium.Rectangle.fromDegrees(...aiLayer.bounds) }), {});
      v.imageryLayers.add(layer); aiRef.current = layer;
      layer.readyEvent.addEventListener(() => { if (!v.isDestroyed()) v.scene.requestRender(); });
    }
    v.scene.requestRender();
  }, [ready, aiLayer?.layer_id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const v = viewerRef.current; const b = aiLayers[0]?.bounds; if (!v || v.isDestroyed() || !b) return;
    v.camera.flyTo({ destination: Cesium.Rectangle.fromDegrees(...b), duration: 0.8 });
  }, [ready, aiLayers]);

  // Leases by risk (fill strength + dash pattern), audit rings, change patches and earlier alerts.
  useEffect(() => {
    const v = viewerRef.current; if (!v || v.isDestroyed()) return;
    v.entities.removeAll();
    const crit = cssColor('--destructive', '#C74646'), info = cssColor('--info', '#3978B8');
    const accent = cssColor('--accent', '#F2B62B'), lease = cssColor('--lease-line', '#176B62');
    const ringC = Cesium.Color.fromCssColorString(theme === 'dark' ? '#C9D1CD' : '#3D4A45');
    // Real leases are drawn once, as the dotted published outline below.
    for (const f of (leases?.features ?? []).filter((x) => x.properties.simulated !== false)) {
      const r = risk[f.properties.lease_id]; const lvl = r?.level ?? 'low';
      rings(f.geometry).forEach((ring, i) => v.entities.add({ id: `lease:${f.properties.lease_id}#${i}`,
        polygon: { hierarchy: cart(ring), material: (lvl === 'high' ? crit : lvl === 'medium' ? crit : lease).withAlpha(lvl === 'high' ? 0.22 : 0.1) },
        polyline: { positions: cart([...ring]), width: 2.5, material: lvl === 'medium'
          ? new Cesium.PolylineDashMaterialProperty({ color: crit, dashLength: 14 }) : lvl === 'high' ? crit : lease } }));
      const c = boundsOf([f.geometry], 0);
      if (c) v.entities.add({ id: `label:${f.properties.lease_id}`, position: Cesium.Cartesian3.fromDegrees((c[0] + c[2]) / 2, c[3]),
        label: { text: `${f.properties.lease_id.split('-').pop()} · ${r ? Math.round(r.score) : '–'}`, font: '600 12px system-ui, sans-serif',
          fillColor: Cesium.Color.fromCssColorString(theme === 'dark' ? '#F4F4EE' : '#1B1B14'), showBackground: true,
          backgroundColor: Cesium.Color.fromCssColorString(theme === 'dark' ? '#16160F' : '#FFFFFF').withAlpha(0.82), backgroundPadding: new Cesium.Cartesian2(6, 3),
          verticalOrigin: Cesium.VerticalOrigin.BOTTOM, pixelOffset: new Cesium.Cartesian2(0, -4), disableDepthTestDistance: Number.POSITIVE_INFINITY } });
    }
    // Real lease outlines (reference only): short dashes in the text colour, labelled with their quality.
    const realC = Cesium.Color.fromCssColorString(theme === 'dark' ? '#F4F4EE' : '#1B1B14');
    for (const f of refLeases?.features ?? []) {
      const p = f.properties;
      rings(f.geometry).forEach((ring, i) => v.entities.add({ id: `real:${p.lease_id}#${i}`,
        polyline: { positions: cart(ring), width: 2, material: new Cesium.PolylineDashMaterialProperty({ color: realC, dashLength: 6, gapColor: Cesium.Color.TRANSPARENT }) } }));
      const c = boundsOf([f.geometry], 0);
      if (c) v.entities.add({ id: `real-label:${p.lease_id}`, position: Cesium.Cartesian3.fromDegrees(c[0], c[3]),
        label: { text: `${p.lessee ?? p.lease_id} · ${t(`quality_${p.boundary_quality}`)}`, font: '600 11px system-ui, sans-serif',
          fillColor: realC, showBackground: true,
          backgroundColor: Cesium.Color.fromCssColorString(theme === 'dark' ? '#16160F' : '#FFFFFF').withAlpha(0.82), backgroundPadding: new Cesium.Cartesian2(6, 3),
          horizontalOrigin: Cesium.HorizontalOrigin.LEFT, verticalOrigin: Cesium.VerticalOrigin.TOP, pixelOffset: new Cesium.Cartesian2(6, 6),
          disableDepthTestDistance: Number.POSITIVE_INFINITY } });
    }
    // OpenStreetMap mine footprints (real, volunteer-mapped, not leases): thin dotted slate line, named.
    const osmC = Cesium.Color.fromCssColorString(theme === 'dark' ? '#9FB3C8' : '#3E5A73');
    for (const f of osm?.features ?? []) {
      const p = f.properties;
      rings(f.geometry).forEach((ring, i) => v.entities.add({ id: `osm:${p.osm_id}#${i}`,
        polyline: { positions: cart(ring), width: p.reshaped_since ? 2.5 : 1.5,
          material: new Cesium.PolylineDashMaterialProperty({ color: osmC, dashLength: 3, gapColor: Cesium.Color.TRANSPARENT }) } }));
      const c = boundsOf([f.geometry], 0);
      if (c && (p.name || p.reshaped_since)) v.entities.add({ id: `osm-label:${p.osm_id}`, position: Cesium.Cartesian3.fromDegrees(c[0], c[1]),
        label: { text: `OSM · ${p.name ?? t('osm_unnamed')}${p.reshaped_since ? ` · ${t('osm_reshaped').replace('{date}', p.reshaped_since)}` : ''}`,
          font: '500 10px system-ui, sans-serif', fillColor: osmC, showBackground: true,
          backgroundColor: Cesium.Color.fromCssColorString(theme === 'dark' ? '#16160F' : '#FFFFFF').withAlpha(0.78), backgroundPadding: new Cesium.Cartesian2(5, 2),
          horizontalOrigin: Cesium.HorizontalOrigin.LEFT, verticalOrigin: Cesium.VerticalOrigin.BOTTOM, pixelOffset: new Cesium.Cartesian2(4, -4),
          disableDepthTestDistance: Number.POSITIVE_INFINITY } });
    }
    for (const [id, g] of Object.entries(buffers)) rings(g).forEach((ring, i) => v.entities.add({ id: `ring:${id}#${i}`,
      polyline: { positions: cart(ring), width: 1.5, material: new Cesium.PolylineDashMaterialProperty({ color: ringC, dashLength: 10 }) } }));
    const shownKeys = new Set(shown.map((a) => a.key));
    for (const f of cands) {
      const p = f.properties; const key = alerts.find((a) => a.kind === 'change' && a.candidate_id === p.candidate_id && a.job_id === p.job_id)?.key;
      if (!key || !shownKeys.has(key)) continue;
      const base = p.location === 'outside' ? crit : info; const isSel = key === sel;
      rings(f.geometry).forEach((ring, i) => v.entities.add({ id: `${key}#${i}`,
        polygon: { hierarchy: cart(ring), material: base.withAlpha(0.4) },
        polyline: { positions: cart(ring), width: isSel ? 4 : 2, material: isSel ? accent : p.review_status === 'needs_review'
          ? new Cesium.PolylineDashMaterialProperty({ color: base, dashLength: 8 }) : base } }));
    }
    for (const a of shown) {
      const isSel = a.key === sel;
      if (a.kind === 'legacy' || !cands.some((f) => f.properties.candidate_id === a.candidate_id && f.properties.job_id === a.job_id)) {
        v.entities.add({ id: `${a.key}#pt`, position: Cesium.Cartesian3.fromDegrees(a.at[0], a.at[1]),
          point: { pixelSize: isSel ? 15 : 11, color: a.kind === 'legacy' ? info : crit, outlineColor: isSel ? accent : Cesium.Color.WHITE,
            outlineWidth: isSel ? 4 : 2, disableDepthTestDistance: Number.POSITIVE_INFINITY } });
      }
    }
    v.scene.requestRender();
  }, [ready, leases, refLeases, osm, risk, buffers, cands, shown, alerts, sel, theme, t]);

  // Frame the district once its leases (or, for All, the alerts) are known.
  useEffect(() => {
    const v = viewerRef.current; if (!v || v.isDestroyed() || !leases) return;
    const real = district ? (refLeases?.features ?? []).map((f) => f.geometry) : [];
    const pts: Geometry[] = district || !legacy?.features.length
      ? [...leases.features.map((f) => f.geometry), ...real] : [...leases.features.map((f) => f.geometry), ...legacy.features.map((f) => f.geometry)];
    const b = boundsOf(pts, 0.15);
    if (b) v.camera.flyTo({ destination: Cesium.Rectangle.fromDegrees(...b), duration: 0.8 });
  }, [ready, leases, legacy, refLeases, district]);

  useEffect(() => {
    const v = viewerRef.current; if (!v || v.isDestroyed() || !cur) return;
    v.camera.flyTo({ destination: Cesium.Cartesian3.fromDegrees(cur.at[0], cur.at[1], cur.kind === 'change' ? 6000 : 25000), duration: 0.7 });
  }, [ready, cur?.key]); // eslint-disable-line react-hooks/exhaustive-deps

  const go = (view: 'change' | 'terrain', leaseId: string) => { onLease(leaseId); onOpen(view); };
  const openCase = async (leaseId: string, note: string) => {
    try { const c = await leaseApi.openCase({ lease_id: leaseId, officer, note }); setMsg(`${t('case_opened')} ${c.case_id}`); }
    catch (e) { setMsg(String(e)); }
  };

  const title = (a: MapAlert) => a.kind === 'change' ? `${a.candidate_id} · ${a.lease_id}` : a.p.alert_id;

  return <section className="screen-page">
    <header className="screen-heading">
      <div>
        <div className="eyebrow">{t('flow_f3')} · {district || t('all_districts')}</div>
        <h1>{t('alerts_title')}</h1>
        <p>{t('alerts_description')}</p>
      </div>
      <div className="screen-heading-meta">
        <div className="seg" role="tablist" aria-label={t('alerts_filter')}>
          {(['all', 'outside', 'legacy'] as const).map((k) => <button key={k} type="button" role="tab" aria-selected={filter === k}
            className={filter === k ? 'on' : ''} onClick={() => setFilter(k)}>{t(`alerts_f_${k}` as never)}</button>)}
        </div>
        <SourceFilter value={source} onChange={setSource} />
      </div>
    </header>
    {error && <div className="error" role="alert">{error}</div>}

    <div className="three-pane alerts-layout">
      <div className="pane list-pane">
        <div className="pane-head"><h2>{t('alerts_for_review')}</h2><span className="muted">{shown.length}</span></div>
        {!audit ? <div className="pane-empty">{t('loading')}</div> : !shown.length ? <div className="pane-empty">{t('alerts_empty')}</div>
          : <ul className="rank-list">{shown.map((a) => <li key={a.key}>
            <button type="button" className={`rank-item ${a.key === sel ? 'selected' : ''}`} aria-current={a.key === sel ? 'true' : undefined}
              onClick={() => selectRef.current(a.key)}>
              <span className="rank-no">{a.kind === 'change' ? (a.location === 'outside' ? <AlertTriangle size={13} /> : <CircleDot size={13} />) : <Satellite size={13} />}</span>
              <span className="rank-body">
                <span className="rank-top">{title(a)}{a.kind === 'change' ? <ReviewState status={a.review_status} /> : <span className="state-pill review">{a.p.status}</span>}</span>
                {a.kind === 'change' ? <>
                  <span className="rank-sub">{t(a.location === 'outside' ? 'change_outside' : 'change_inside')} · {ha(a.area_m2)} ha ± {ha(areaUnc(a.area_m2))}</span>
                  <span className="rank-sub">{a.before} → {a.after}</span>
                </> : <>
                  <span className="rank-sub">{a.p.district} · {a.p.mineral} · {t('earlier_alert')}</span>
                  <span className="rank-sub">{fmtInt(a.p.measured_volume_m3)} m³ ± {fmtInt(a.p.measured_unc_m3_1sigma)}</span>
                </>}
              </span>
            </button>
          </li>)}</ul>}
      </div>

      <div className="pane map-pane alerts-map">
        <div ref={host} className="alerts-canvas" role="img" aria-label={t('monitoring_map')} />
        {mapError && <div className="twin-error" role="alert">{mapError}</div>}
        <div className="twin-tools">
          <div className="seg">
            <button type="button" className={basemap === 'satellite' ? 'on' : ''} aria-pressed={basemap === 'satellite'} onClick={() => setBasemap('satellite')}>{t('basemap_satellite')}</button>
            <button type="button" className={basemap === 'theme' ? 'on' : ''} aria-pressed={basemap === 'theme'} onClick={() => setBasemap('theme')}>{t('basemap_theme')}</button>
          </div>
          <div className="ai-layer-tools">
            <select className="dialog-select" aria-label={t('ai_site')} value={aiSite} onChange={(e) => setAiSite(e.target.value)}>
              <option value="">{t('ai_layers_off')}</option>
              {sites.map((s) => <option key={s} value={s}>{s.replace(/_/g, ' ')}</option>)}
            </select>
            {aiSite && <select className="dialog-select" aria-label={t('ai_layer')} value={aiKind} onChange={(e) => setAiKind(e.target.value as AiKind)}>
              {AI_KINDS.map((k) => <option key={k} value={k}>{t(`ai_${k}`)}</option>)}
            </select>}
            {aiSite && <small role="status">{aiLayer ? `${aiLayer.acq_date} · ${t('ai_screening_note')}` : t('ai_no_layer')}</small>}
          </div>
        </div>
        <div className="twin-legend geo-legend" aria-label={t('map_legend')}>
          <span><i className="lg-risk high" />{t('risk_high')}</span>
          <span><i className="lg-risk medium" />{t('risk_medium')}</span>
          <span><i className="lg-lease" />{t('lease_boundary')} <SimTag /></span>
          <span><i className="lg-ring" />{t('audit_ring')}</span>
          {!!refLeases?.features.length && <span title={t('real_lease_hint')}><i className="lg-real" />{t('real_lease_outline')}</span>}
          {!!osm?.features.length && <span title={t('osm_mine_hint')}><i className="lg-osm" />{t('osm_mine_outline').replace('{date}', osm.features[0].properties.as_of)}</span>}
          <span><i className="lg-out" />{t('change_outside')}</span>
          <span><i className="lg-in" />{t('change_inside')}</span>
          <span><i className="lg-dot" />{t('earlier_alert')}</span>
        </div>
        {cur && popup && <div ref={popRef} className="alert-pop" data-at={cur.at.join(',')} role="dialog" aria-label={title(cur)} style={{ visibility: 'hidden' }}>
          <div className="alert-pop-head"><strong>{title(cur)}</strong>
            <button type="button" className="icon-x" aria-label={t('close')} onClick={() => setPopup(false)}><X size={13} /></button></div>
          {cur.kind === 'change' ? <>
            <div className="muted">{t(cur.location === 'outside' ? 'change_outside' : 'change_inside')} · {ha(cur.area_m2)} ha</div>
            <div className="alert-pop-actions">
              <button type="button" className="btn primary sm" onClick={() => go('change', cur.lease_id)}><GitCompareArrows size={13} />{t('compare_dates')}</button>
              <button type="button" className="btn ghost sm" onClick={() => go('terrain', cur.lease_id)}><Mountain size={13} />{t('measure_volume')}</button>
            </div>
          </> : <div className="muted">{cur.p.district} · {fmtInt(cur.p.measured_volume_m3)} m³</div>}
        </div>}
      </div>

      <div className="pane detail-pane">
        {!cur ? <div className="pane-empty">{t('alerts_pick')}</div> : cur.kind === 'change' ? <>
          <div className="halt-head">
            <div>
              <div className="section-label">{t('alert_details')}</div>
              <h2 className="halt-lease">{cur.candidate_id}</h2>
              <div className="muted">{cur.lease_id} · {t(cur.location === 'outside' ? 'change_outside' : 'change_inside')}</div>
            </div>
            <ReviewState status={cur.review_status} />
          </div>
          <div className="metric-grid">
            <div className="metric"><span className="metric-label">{t('changed_area')}</span><span className="metric-value">{ha(cur.area_m2)} ha</span>
              <span className="uncertainty">± {ha(areaUnc(cur.area_m2))} ha ({t('edge_pixels')})</span></div>
            <div className="metric"><span className="metric-label">{t('detection_score')}</span><span className="metric-value">{cur.score?.toFixed(2) ?? '–'}</span>
              <span className="metric-foot">{t('not_verdict')}</span></div>
            <div className="metric"><span className="metric-label">{t('volume')}</span><span className="metric-value">–</span>
              <span className="metric-foot">{t('volume_not_measured')}</span></div>
            <div className="metric"><span className="metric-label">{t('lease_risk')}</span>
              <span className="metric-value">{risk[cur.lease_id] ? <RiskBadge score={risk[cur.lease_id].score} level={risk[cur.lease_id].level} /> : '–'}</span>
              <span className="metric-foot">{t(`quota_${risk[cur.lease_id]?.quota_state ?? 'within'}` as never)}</span></div>
          </div>
          <div>
            <div className="section-label">{t('permit_check')}</div>
            {(() => { const l = leases?.features.find((f) => f.properties.lease_id === cur.lease_id)?.properties; if (!l) return null;
              const expired = cur.after && l.valid_to && l.valid_to < cur.after;
              return <ul className="check-list">
                <li>{expired ? <Clock3 size={13} className="bad" /> : <CircleDot size={13} />}{validity(l.valid_from, l.valid_to, t('lease_valid'), t('validity_unknown'))}{expired ? ` · ${t('flag_activity_after_lease_expiry')}` : ''}</li>
                <li>{cur.location === 'outside' ? <AlertTriangle size={13} className="bad" /> : <CircleDot size={13} />}{t(cur.location === 'outside' ? 'outside_permitted_area' : 'inside_permitted_area')}</li>
                <li><CircleDot size={13} />{l.lessee} · {l.mineral} <LeaseTag simulated={l.simulated} quality={l.boundary_quality} /></li>
              </ul>; })()}
          </div>
          <div>
            <div className="section-label">{t('evidence_source')}</div>
            <p className="muted">Sentinel-2 · {cur.before} → {cur.after} · {t('change_run')} {cur.job_id?.slice(0, 8) ?? '–'}</p>
          </div>
          <div className="panel-actions">
            <button type="button" className="btn primary" onClick={() => go('change', cur.lease_id)}><GitCompareArrows size={14} />{t('compare_dates')}</button>
            <button type="button" className="btn ghost" onClick={() => go('terrain', cur.lease_id)}><Mountain size={14} />{t('measure_volume')}</button>
            <button type="button" className="btn ghost" onClick={() => openCase(cur.lease_id, `From change alert ${cur.candidate_id}`)}><FolderOpen size={14} />{t('open_evidence_case')}</button>
          </div>
          {msg && <p className="sample-notice" role="status">{msg} {msg.startsWith(t('case_opened')) && <button type="button" className="btn ghost sm" onClick={() => onOpen('cases')}>{t('open_case_btn')}</button>}</p>}
          <p className="disclaimer">{t('alerts_disclaimer')}</p>
        </> : <>
          <div className="halt-head">
            <div>
              <div className="section-label">{t('alert_details')} · {t('earlier_alert')}</div>
              <h2 className="halt-lease">{cur.p.alert_id} <SimTag /></h2>
              <div className="muted">{cur.p.district} · {cur.p.mineral} · {cur.p.permit_id ?? t('no_permit')}</div>
            </div>
            <span className="state-pill review">{cur.p.status}</span>
          </div>
          <div className="metric-grid">
            <div className="metric"><span className="metric-label">{t('measured_volume')}</span><span className="metric-value">{fmtInt(cur.p.measured_volume_m3)} m³</span>
              <span className="uncertainty">± {fmtInt(cur.p.measured_unc_m3_1sigma)} m³ (1σ)</span></div>
            <div className="metric"><span className="metric-label">{t('declared_etp')}</span><span className="metric-value">{fmtInt(cur.p.declared_etp_volume_m3)} m³</span></div>
            <div className="metric"><span className="metric-label">{t('excess_volume')}</span><span className="metric-value">{fmtInt(cur.p.excess_volume_m3)} m³</span></div>
            <div className="metric"><span className="metric-label">{t('penalty_estimate')}</span><span className="metric-value">{fmtCrore(cur.p.penalty_estimate_inr)}</span>
              <span className="metric-foot">{t('placeholder_rate')}</span></div>
          </div>
          <ul className="check-list">
            <li><Moon size={13} />{cur.p.night_detections} {t('night_detections')}</li>
            <li><Clock3 size={13} />{cur.p.monsoon_detections} {t('monsoon_detections')}</li>
            <li><AlertTriangle size={13} className="bad" />{cur.p.outside_permit_detections} {t('outside_permit_detections')}</li>
          </ul>
          <p className="muted">{t('activity_detected')} {cur.p.activity_detected}{cur.p.notice_issued ? ` · ${t('notice_issued_on')} ${cur.p.notice_issued}` : ''}</p>
          <p className="disclaimer">{t('legacy_disclaimer')}</p>
        </>}
      </div>
    </div>
  </section>;
}
