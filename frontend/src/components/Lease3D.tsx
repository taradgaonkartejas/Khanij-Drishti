import { useEffect, useMemo, useRef, useState } from 'react';
import * as Cesium from 'cesium';
import 'cesium/Build/Cesium/Widgets/widgets.css';
import { Info, Mountain, RotateCcw, RotateCw, Square } from 'lucide-react';
import type { FeatureCollection, Geometry, MultiPolygon, Polygon, Position } from 'geojson';
import { fileUrl, leaseApi, type CandidateProps, type ChangeRun, type Layer, type LeaseDetail } from '../api';
import { createGlobalTerrainProvider, createSatelliteImageryProvider } from '../mapProviders';
import { useI18n } from '../i18n';
import { boundsOf } from './GeoCanvas';
import { nearestS2 } from './LeaseAudit';
import { LeaseTag, MINERAL_RAMP } from './leaseShared';

type Fc<P> = FeatureCollection<Polygon | MultiPolygon, P>;
type Drape = 'after' | 'before' | 'height' | 'mineral';
type ViewMode = 'iso' | 'top';

const rings = (g: Geometry | null | undefined): Position[][] =>
  !g ? [] : g.type === 'Polygon' ? [g.coordinates[0]] : g.type === 'MultiPolygon' ? g.coordinates.map((p) => p[0]) : [];
const toCart = (r: Position[]) => Cesium.Cartesian3.fromDegreesArray(r.flatMap(([x, y]) => [x, y]));
const css = (name: string, fallback: string) =>
  Cesium.Color.fromCssColorString(getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback);
const ha = (m2: number) => (m2 / 10_000).toFixed(1);

// Height colours: one hue family, low = dark green, high = light sand, so pits (low) read darker than benches and hills.
const RAMP = ['#1f4d3a', '#3d7a4f', '#7da35a', '#c9c27a', '#efe3bf'];

function rampMaterial(min: number, max: number) {
  const canvas = document.createElement('canvas');
  canvas.width = 256; canvas.height = 1;
  const ctx = canvas.getContext('2d')!;
  const g = ctx.createLinearGradient(0, 0, 256, 0);
  RAMP.forEach((c, i) => g.addColorStop(i / (RAMP.length - 1), c));
  ctx.fillStyle = g; ctx.fillRect(0, 0, 256, 1);
  return new Cesium.Material({
    fabric: { type: 'ElevationRamp', uniforms: { image: canvas, minimumHeight: min, maximumHeight: max } },
    translucent: false,
  });
}

/** Step 2 in 3D: the lease, its audit ring and the detected change draped on terrain, seen at an isometric angle. */
export default function Lease3D({ leaseId }: { leaseId: string }) {
  const { t } = useI18n();
  const host = useRef<HTMLDivElement>(null);
  const viewerRef = useRef<Cesium.Viewer | null>(null);
  const sceneRef = useRef<Cesium.ImageryLayer | null>(null);
  const [ready, setReady] = useState(false);
  const [terrainReady, setTerrainReady] = useState(false);
  const [mapError, setMapError] = useState<string | null>(null);
  const [flat, setFlat] = useState(false);
  const [detail, setDetail] = useState<LeaseDetail | null>(null);
  const [cands, setCands] = useState<Fc<CandidateProps> | null>(null);
  const [run, setRun] = useState<ChangeRun | null>(null);
  const [layers, setLayers] = useState<Layer[]>([]);
  const [drape, setDrape] = useState<Drape>('after');
  const [mode, setMode] = useState<ViewMode>('iso');
  const [heading, setHeading] = useState(45);
  const [exaggeration, setExaggeration] = useState(3);
  const [range, setRange] = useState<[number, number] | null>(null);

  useEffect(() => {
    let live = true;
    setDetail(null); setCands(null); setRun(null); setLayers([]); setRange(null);
    leaseApi.lease(leaseId).then((d) => {
      if (!live) return;
      setDetail(d);
      const aoi = d.lease.properties.aoi_id;
      leaseApi.allLayers(aoi).then((l) => live && setLayers(l)).catch(() => undefined);
      leaseApi.latestRun(aoi).then((r) => live && setRun(r)).catch(() => undefined);
    }).catch((e) => live && setMapError(String(e)));
    leaseApi.candidates(leaseId).then((c) => live && setCands(c)).catch(() => live && setCands(null));
    return () => { live = false; };
  }, [leaseId]);

  const before = useMemo(() => nearestS2(layers, run?.before_date ?? null), [layers, run]);
  const after = useMemo(() => nearestS2(layers, run?.after_date ?? null), [layers, run]);
  const mineralLayer = useMemo(() => nearestS2(layers, run?.after_date ?? null, 's2_min_ironoxide')
    ?? nearestS2(layers, run?.after_date ?? null, 's2_min_darkore'), [layers, run]);
  const shown = drape === 'before' ? before : drape === 'after' ? after : drape === 'mineral' ? mineralLayer : null;
  const totals = useMemo(() => (cands?.features ?? []).reduce((a, f) => ({
    inside: a.inside + (f.properties.inside_m2 ?? 0), outside: a.outside + (f.properties.outside_m2 ?? 0),
  }), { inside: 0, outside: 0 }), [cands]);
  const box = useMemo(() => detail ? boundsOf([detail.audit_buffer.geometry], 0.3) : null, [detail]);

  // Viewer on open elevation tiles (about 30 m); falls back to a flat globe if terrain cannot load.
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
      setMapError(e instanceof Error ? e.message : t('webgl_lost'));
      return;
    }
    viewerRef.current = viewer;
    viewer.resolutionScale = Math.min(window.devicePixelRatio || 1, 1.5);
    viewer.scene.globe.depthTestAgainstTerrain = true;
    if (viewer.scene.skyAtmosphere) viewer.scene.skyAtmosphere.show = false;
    const bg = css('--surface', '#dfe7e3');
    viewer.scene.backgroundColor = bg; viewer.scene.globe.baseColor = bg;
    viewer.imageryLayers.addImageryProvider(createSatelliteImageryProvider(), 0);
    createGlobalTerrainProvider().then((tp) => {
      if (viewer.isDestroyed()) return;
      viewer.terrainProvider = tp; setTerrainReady(true); viewer.scene.requestRender();
    }).catch(() => setFlat(true));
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
    v.scene.verticalExaggeration = exaggeration;
    v.scene.requestRender();
  }, [ready, exaggeration]);

  // Height range of the area, sampled from the terrain once it is ready (for the colour ramp and its legend).
  useEffect(() => {
    const v = viewerRef.current; if (!v || v.isDestroyed() || !terrainReady || !box) return;
    const [w, s, e, n] = box;
    const pts: Cesium.Cartographic[] = [];
    for (let i = 0; i <= 12; i++) for (let j = 0; j <= 12; j++)
      pts.push(Cesium.Cartographic.fromDegrees(w + (e - w) * i / 12, s + (n - s) * j / 12));
    let live = true;
    Cesium.sampleTerrain(v.terrainProvider, 12, pts).then((got) => {
      if (!live) return;
      const hs = got.map((p) => p.height).filter((h) => Number.isFinite(h));
      if (hs.length) setRange([Math.floor(Math.min(...hs)), Math.ceil(Math.max(...hs))]);
    }).catch(() => undefined);
    return () => { live = false; };
  }, [terrainReady, box]);

  // The globe material sees exaggerated heights, so the ramp limits are scaled to match.
  // Drape: the Sentinel-2 natural-colour scene (before or after), or height colours.
  useEffect(() => {
    const v = viewerRef.current; if (!v || v.isDestroyed()) return;
    if (sceneRef.current) { v.imageryLayers.remove(sceneRef.current, true); sceneRef.current = null; }
    v.scene.globe.material = drape === 'height' && range ? rampMaterial(range[0] * exaggeration, range[1] * exaggeration) : undefined;
    if (shown?.bounds) {
      const layer = Cesium.ImageryLayer.fromProviderAsync(
        Cesium.SingleTileImageryProvider.fromUrl(fileUrl(shown.url), { rectangle: Cesium.Rectangle.fromDegrees(...shown.bounds) }), {});
      v.imageryLayers.add(layer); sceneRef.current = layer;
      layer.readyEvent.addEventListener(() => v.scene.requestRender());
    }
    v.scene.requestRender();
  }, [ready, drape, shown?.layer_id, range, exaggeration]); // eslint-disable-line react-hooks/exhaustive-deps

  // Lease boundary, audit ring and change (outside red, inside blue), clamped to the ground.
  useEffect(() => {
    const v = viewerRef.current; if (!v || v.isDestroyed() || !detail) return;
    v.entities.removeAll();
    const leaseC = css('--lease-line', '#176B62');
    for (const r of rings(detail.lease.geometry)) {
      v.entities.add({ polyline: { positions: toCart(r), width: 4, clampToGround: true, material: leaseC } });
    }
    for (const r of rings(detail.audit_buffer.geometry)) {
      v.entities.add({ polyline: { positions: toCart(r), width: 2, clampToGround: true,
        material: new Cesium.PolylineDashMaterialProperty({ color: Cesium.Color.WHITE.withAlpha(0.9), dashLength: 14 }) } });
    }
    const out = css('--destructive', '#C74646'), inn = css('--info', '#3978B8');
    (cands?.features ?? []).forEach((f) => rings(f.geometry).forEach((r) => {
      const c = f.properties.location === 'outside' ? out : inn;
      v.entities.add({ polygon: { hierarchy: toCart(r), material: c.withAlpha(0.45), classificationType: Cesium.ClassificationType.TERRAIN } });
      v.entities.add({ polyline: { positions: toCart(r), width: 2, clampToGround: true, material: c } });
    }));
    v.scene.requestRender();
  }, [ready, detail, cands]);

  // Camera: isometric (45 degree steps of heading, 35 degree tilt) or straight down, centred on the audit ring.
  useEffect(() => {
    const v = viewerRef.current; if (!v || v.isDestroyed() || !box) return;
    const [w, s, e, n] = box;
    const cx = (w + e) / 2, cy = (s + n) / 2;
    const span = Math.max((e - w) * 111320 * Math.cos(cy * Math.PI / 180), (n - s) * 111320);
    const pitch = mode === 'top' ? -90 : -35;
    const rangeM = mode === 'top' ? span * 1.25 : span * 1.45;
    v.camera.flyToBoundingSphere(new Cesium.BoundingSphere(Cesium.Cartesian3.fromDegrees(cx, cy, range ? (range[0] + range[1]) / 2 : 0), span / 2), {
      offset: new Cesium.HeadingPitchRange(Cesium.Math.toRadians(heading), Cesium.Math.toRadians(pitch), rangeM), duration: 0.9,
    });
  }, [ready, box, mode, heading, range]);

  const props = detail?.lease.properties;
  return <section className="lease3d" aria-label={t('view_3d')}>
    <div className="lease3d-stage">
      <div ref={host} className="twin-canvas" />
      <div className="lease3d-tools" role="toolbar" aria-label={t('view_3d')}>
        <div className="seg" role="group" aria-label={t('view_angle')}>
          <button type="button" className={mode === 'iso' ? 'on' : ''} aria-pressed={mode === 'iso'} onClick={() => setMode('iso')}><Mountain size={13} />{t('view_iso')}</button>
          <button type="button" className={mode === 'top' ? 'on' : ''} aria-pressed={mode === 'top'} onClick={() => setMode('top')}><Square size={13} />{t('view_top')}</button>
        </div>
        <button type="button" className="icon-btn" aria-label={t('rotate_left')} title={t('rotate_left')} onClick={() => setHeading((h) => (h + 270) % 360)}><RotateCcw size={15} /></button>
        <button type="button" className="icon-btn" aria-label={t('rotate_right')} title={t('rotate_right')} onClick={() => setHeading((h) => (h + 90) % 360)}><RotateCw size={15} /></button>
        <div className="seg" role="group" aria-label={t('drape')}>
          {(['before', 'after', 'height', 'mineral'] as Drape[]).filter((d) => d !== 'mineral' || mineralLayer).map((d) => <button key={d} type="button"
            className={drape === d ? 'on' : ''} aria-pressed={drape === d} onClick={() => setDrape(d)} disabled={d === 'height' && !range}>
            {d === 'height' ? t('drape_height') : d === 'mineral' ? t('mineral_ironoxide') : `${t(d)} ${(d === 'before' ? before : after)?.acq_date ?? ''}`}</button>)}
        </div>
        <label className="twin-exag">{t('height_x')}
          <select value={exaggeration} onChange={(e) => setExaggeration(+e.target.value)} aria-label={t('height_x')}>
            {[1, 3, 5, 10].map((x) => <option key={x} value={x}>{x}×</option>)}
          </select>
        </label>
      </div>
      <div className="lease3d-answer" role="status">
        <strong>{props?.lease_id}</strong> <LeaseTag simulated={props?.simulated} quality={props?.boundary_quality} />
        <span className="ans-out"><i className="lg-out" />{t('change_outside')}: <b>{ha(totals.outside)} ha</b></span>
        <span className="ans-in"><i className="lg-in" />{t('change_inside')}: <b>{ha(totals.inside)} ha</b></span>
      </div>
      <div className="geo-legend lease3d-legend">
        <span><i className="lg-lease" />{t('lease_boundary')}</span>
        <span><i className="lg-ring" />{t('audit_ring')}</span>
        <span><i className="lg-out" />{t('change_outside')}</span>
        <span><i className="lg-in" />{t('change_inside')}</span>
        {drape === 'height' && range && <span className="ramp-key">
          <b>{range[0]} m</b><i className="ramp" style={{ background: `linear-gradient(90deg, ${RAMP.join(',')})` }} /><b>{range[1]} m</b></span>}
        {drape === 'mineral' && <span className="ramp-key">{t('mineral_low')}<i className="ramp" style={{ background: MINERAL_RAMP }} />{t('mineral_high')}</span>}
        <span className="credit">{drape === 'height' ? t('height_credit') : drape === 'mineral' ? t('mineral_legend') : t('s2_legend_natural')}</span>
      </div>
      {(mapError || flat) && <div className="twin-error" role="alert"><Info size={14} /> {mapError ?? t('twin_flat')}</div>}
    </div>
    <p className="disclaimer">{t('lease3d_note')}</p>
  </section>;
}
