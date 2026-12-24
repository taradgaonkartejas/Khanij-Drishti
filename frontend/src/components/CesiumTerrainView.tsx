import { useEffect, useRef, useState } from 'react';
import * as Cesium from 'cesium';
import 'cesium/Build/Cesium/Widgets/widgets.css';
import { useI18n } from '../i18n';
import { Activity, Compass, Crosshair, Layers3, MapPinned, Mountain } from 'lucide-react';
import { Button } from './ui/Button';
import { Popover } from './ui/Popover';
import type { SurfaceMode, TerrainAnalysis, TerrainRegion } from './terrainTypes';
import { CandidateRegionsToolCard, ElevationProfileToolCard, PointInspectionToolCard, SurfaceDisplayToolCard } from './TerrainToolCards';
import type { TerrainPointInspection, TerrainProfilePoint } from './TerrainToolCards';
import { deriveTerrain, type TerrainDerivatives } from './terrainDerivatives';
import { createGlobalTerrainProvider, createSatelliteImageryProvider, createThemeImageryProvider } from '../mapProviders';

type BaseLayer = 'satellite' | 'theme';
type MapTheme = 'light' | 'dark';

interface Props {
  analysis: TerrainAnalysis | null;
  mode: SurfaceMode;
  exaggeration: number;
  opacity: number;
  baseLayer: BaseLayer;
  theme: MapTheme;
  showDem: boolean;
  isDemo: boolean;
  hasPair: boolean;
  focusCoordinate: { longitude: number; latitude: number; height: number; key: number } | null;
  candidateRegions: TerrainRegion[];
  filteredRegions: TerrainRegion[];
  matchingRegionCount: number;
  minRegionAreaHa: number;
  minRegionExcessDepth: number;
  onMinRegionAreaChange: (value: number) => void;
  onMinRegionDepthChange: (value: number) => void;
  onFocusRegion: (region: TerrainRegion) => void;
  onModeChange: (mode: SurfaceMode) => void;
  onBasemapChange: (base: BaseLayer) => void;
  onMapError: (message: string) => void;
  /** Boundaries drawn on the surface (lease, audit ring). Rings are [lon, lat] lists. */
  outlines?: TerrainOutline[];
}

export interface TerrainOutline { id: string; rings: [number, number][][]; color: string; dashed?: boolean }

/** Densify a ring and lift each vertex onto the displayed mesh so outlines stay visible above it. */
function outlinePositions(ring: [number, number][], analysis: TerrainAnalysis | null, mode: SurfaceMode, exaggeration: number) {
  const pts: [number, number][] = [];
  for (let i = 0; i < ring.length - 1; i += 1) {
    const [a, b] = [ring[i], ring[i + 1]];
    const steps = Math.max(1, Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / 0.0002));
    for (let k = 0; k < steps; k += 1) pts.push([a[0] + (b[0] - a[0]) * k / steps, a[1] + (b[1] - a[1]) * k / steps]);
  }
  pts.push(ring[ring.length - 1]);
  if (!analysis) return { clamp: true, positions: pts.map(([x, y]) => Cesium.Cartesian3.fromDegrees(x, y)) };
  const { grid } = analysis;
  const { source, min } = elevationSamples(analysis, mode === 'before' ? 'before' : 'after');
  const c = grid.coordinates;
  const lon0 = c[0][0][0], lon1 = c[0][grid.width - 1][0], lat0 = c[0][0][1], lat1 = c[grid.height - 1][0][1];
  const positions = pts.map(([x, y]) => {
    const col = Math.round((x - lon0) / (lon1 - lon0) * (grid.width - 1));
    const row = Math.round((y - lat0) / (lat1 - lat0) * (grid.height - 1));
    const z = source[row]?.[col];
    const h = z === null || z === undefined || !Number.isFinite(z) ? min : z;
    return Cesium.Cartesian3.fromDegrees(x, y, min + (h - min) * exaggeration + 4);
  });
  return { clamp: false, positions };
}

const CUT = ['#e5cf55', '#eda844', '#e7763d', '#c83d37'];
const FILL = ['#2367a5', '#318db8', '#4db6cb', '#94e5e6'];
const ELEVATION = ['#426d5b', '#648664', '#89976b', '#b3a66c', '#d0bb83', '#e4d8b8'];
const SLOPE_RAMP = ['#2c7bb6', '#abd9e9', '#ffffbf', '#fdae61', '#d7191c'];
function elevationSamples(analysis: TerrainAnalysis, mode: SurfaceMode) {
  const source = mode === 'before' ? analysis.grid.before_elevation_m : analysis.grid.elevation_m;
  // Keep one scale for both dates so the same color means the same elevation.
  const values = [...analysis.grid.before_elevation_m.flat(), ...analysis.grid.elevation_m.flat()]
    .filter((value): value is number => value !== null && Number.isFinite(value));
  return { source, min: values.length ? Math.min(...values) : 0, max: values.length ? Math.max(...values) : 1 };
}

function elevationUnitLabel(analysis: TerrainAnalysis): string {
  const units = analysis.provenance?.sources.map((source) => source.vertical_units?.trim().toLowerCase());
  const taggedMetres = !!units?.length && units.every((unit) => unit && ['m', 'metre', 'metres', 'meter', 'meters'].includes(unit));
  return taggedMetres ? 'm' : 'units unverified';
}

type AnalysisTool = 'off' | 'point' | 'profile';

function nearestGridCell(analysis: TerrainAnalysis, longitude: number, latitude: number): { row: number; col: number } | null {
  const { coordinates, width, height } = analysis.grid;
  let west = Infinity, east = -Infinity, south = Infinity, north = -Infinity;
  let bestRow = -1, bestCol = -1, bestDistance = Infinity;
  const cosine = Math.cos(Cesium.Math.toRadians(latitude));
  for (let row = 0; row < height; row += 1) {
    for (let col = 0; col < width; col += 1) {
      const point = coordinates[row]?.[col];
      if (!point || !Number.isFinite(point[0]) || !Number.isFinite(point[1])) continue;
      west = Math.min(west, point[0]); east = Math.max(east, point[0]);
      south = Math.min(south, point[1]); north = Math.max(north, point[1]);
      const dx = (point[0] - longitude) * cosine;
      const dy = point[1] - latitude;
      const distance = dx * dx + dy * dy;
      if (distance < bestDistance) { bestDistance = distance; bestRow = row; bestCol = col; }
    }
  }
  if (bestRow < 0) return null;
  const halfCellLon = (east - west) / Math.max(2 * (width - 1), 1);
  const halfCellLat = (north - south) / Math.max(2 * (height - 1), 1);
  if (longitude < west - halfCellLon || longitude > east + halfCellLon
    || latitude < south - halfCellLat || latitude > north + halfCellLat) return null;
  return { row: bestRow, col: bestCol };
}

function sampleGrid(grid: (number | null)[][], row: number, col: number): number | null {
  const value = grid[row]?.[col];
  return value !== null && value !== undefined && Number.isFinite(value) ? value : null;
}

function elevationRampColor(value: number, min: number, max: number): string {
  const normalized = Math.max(0, Math.min(1, (value - min) / Math.max(max - min, 0.001)));
  // Quantize the continuous ramp enough to keep Cesium's per-color batches bounded,
  // without the six broad elevation bands that made the surface look like patches.
  const levels = 96;
  const scaled = Math.round(normalized * (levels - 1)) / (levels - 1) * (ELEVATION.length - 1);
  const index = Math.min(ELEVATION.length - 2, Math.floor(scaled));
  const low = Cesium.Color.fromCssColorString(ELEVATION[index]) ?? Cesium.Color.LIGHTGRAY;
  const high = Cesium.Color.fromCssColorString(ELEVATION[index + 1]) ?? Cesium.Color.WHITE;
  return Cesium.Color.lerp(low, high, scaled - index, new Cesium.Color()).toCssColorString();
}

function safeCellColor(analysis: TerrainAnalysis, mode: SurfaceMode, row: number, col: number,
  elevationMin: number, elevationMax: number, derivatives: TerrainDerivatives | null): string {
  const { grid } = analysis;
  if (mode === 'slope' && derivatives) {
    const degrees = derivatives.slope[row]?.[col] ?? 0;
    const index = Math.max(0, Math.min(SLOPE_RAMP.length - 1, Math.floor(degrees / 10)));
    return SLOPE_RAMP[index];
  }
  if (mode === 'hillshade' && derivatives) {
    const gray = Math.round(derivatives.hillshade[row]?.[col] ?? 0).toString(16).padStart(2, '0');
    return `#${gray}${gray}${gray}`;
  }
  if (mode === 'change') {
    const fill = grid.fill_m[row]?.[col] ?? 0;
    const cut = grid.removed_m[row]?.[col] ?? 0;
    if (fill > 0) return FILL[Math.min(3, Math.floor(Math.log2(fill + 1)))];
    if (cut > 0) return CUT[Math.min(3, Math.floor(Math.log2(cut + 1)))];
    return '#778b76';
  }
  const source = mode === 'before' ? grid.before_elevation_m : grid.elevation_m;
  const samples = [source[row]?.[col], source[row]?.[col + 1], source[row + 1]?.[col], source[row + 1]?.[col + 1]]
    .filter((sample): sample is number => sample !== null && sample !== undefined && Number.isFinite(sample));
  const value = samples.length ? samples.reduce((sum, sample) => sum + sample, 0) / samples.length : elevationMin;
  return elevationRampColor(value, elevationMin, elevationMax);
}

function makeMesh(analysis: TerrainAnalysis, mode: SurfaceMode, exaggeration: number, opacity: number) {
  const { grid } = analysis;
  const { source: surface, min: baseElevation, max: elevationMax } = elevationSamples(analysis, mode);
  const derivatives = mode === 'slope' || mode === 'hillshade' ? deriveTerrain(analysis) : null;
  const vertexCache: (Cesium.Cartesian3 | null)[][] = Array.from({ length: grid.height }, () => Array(grid.width).fill(null));
  const getVertex = (row: number, col: number) => {
    const cached = vertexCache[row]?.[col];
    if (cached) return cached;
    const ll = grid.coordinates[row]?.[col];
    const z = surface[row]?.[col];
    const validForLayer = mode === 'change' ? grid.change_m[row]?.[col] : z;
    if (!ll || z === null || z === undefined || !Number.isFinite(z)
      || validForLayer === null || validForLayer === undefined || !Number.isFinite(validForLayer)) return null;
    const raised = baseElevation + (z - baseElevation) * exaggeration;
    // A small lift avoids coincident-surface artifacts over the independent globe terrain.
    const point = Cesium.Cartesian3.fromDegrees(ll[0], ll[1], raised + 0.2);
    vertexCache[row][col] = point;
    return point;
  };

  const batches = new Map<string, { color: Cesium.Color; positions: number[]; indices: number[] }>();
  for (let row = 0; row < grid.height - 1; row += 1) {
    for (let col = 0; col < grid.width - 1; col += 1) {
      const corners = [getVertex(row, col), getVertex(row, col + 1), getVertex(row + 1, col), getVertex(row + 1, col + 1)];
      if (corners.some((point) => point === null)) continue;
      const colorHex = safeCellColor(analysis, mode, row, col, baseElevation, elevationMax, derivatives);
      let batch = batches.get(colorHex);
      if (!batch) {
        const color = Cesium.Color.fromCssColorString(colorHex) ?? Cesium.Color.LIGHTGRAY;
        color.alpha = opacity;
        batch = { color, positions: [], indices: [] };
        batches.set(colorHex, batch);
      }
      for (const triangle of [[0, 2, 1], [1, 2, 3]]) {
        const points = triangle.map((index) => corners[index]!) as Cesium.Cartesian3[];
        const start = batch.positions.length / 3;
        for (const point of points) batch.positions.push(point.x, point.y, point.z);
        batch.indices.push(start, start + 1, start + 2);
      }
    }
  }

  const instances: Cesium.GeometryInstance[] = [];
  for (const [id, batch] of batches) {
    const positions = new Float64Array(batch.positions);
    const attributes = new Cesium.GeometryAttributes();
    attributes.position = new Cesium.GeometryAttribute({
      componentDatatype: Cesium.ComponentDatatype.DOUBLE,
      componentsPerAttribute: 3,
      values: positions,
    });
    const geometry = new Cesium.Geometry({
      attributes,
      indices: new Uint32Array(batch.indices),
      primitiveType: Cesium.PrimitiveType.TRIANGLES,
      boundingSphere: Cesium.BoundingSphere.fromVertices(positions),
    });
    instances.push(new Cesium.GeometryInstance({
      id: `terrain-${id}`,
      geometry,
      attributes: { color: Cesium.ColorGeometryInstanceAttribute.fromColor(batch.color) },
    }));
  }
  if (!instances.length) return null;
  return new Cesium.Primitive({
    geometryInstances: instances,
    appearance: new Cesium.PerInstanceColorAppearance({ flat: true, translucent: opacity < 0.99, closed: false }),
    asynchronous: false,
    allowPicking: false,
  });
}

function imageryProvider(base: BaseLayer, theme: MapTheme, onError: () => void) {
  return base === 'satellite'
    ? createSatelliteImageryProvider(onError)
    : createThemeImageryProvider(theme, onError);
}

export function CesiumTerrainView({ outlines, analysis, mode, exaggeration, opacity, baseLayer, theme, showDem, isDemo, hasPair, focusCoordinate,
  candidateRegions, filteredRegions, matchingRegionCount, minRegionAreaHa, minRegionExcessDepth,
  onMinRegionAreaChange, onMinRegionDepthChange, onFocusRegion, onModeChange, onBasemapChange, onMapError }: Props) {
  const { t } = useI18n();
  const host = useRef<HTMLDivElement>(null);
  const viewerRef = useRef<Cesium.Viewer | null>(null);
  const globalTerrainRef = useRef<Cesium.TerrainProvider | null>(null);
  const [openTool, setOpenTool] = useState<'map' | 'view' | null>(null);
  const [toolCards, setToolCards] = useState({ surface: false, regions: false });
  const propsRef = useRef({ analysis, mode, exaggeration, opacity, baseLayer, theme, showDem, onMapError });
  propsRef.current = { analysis, mode, exaggeration, opacity, baseLayer, theme, showDem, onMapError };
  const meshRef = useRef<Cesium.Primitive | null>(null);
  const imageryRef = useRef<Cesium.ImageryLayer | null>(null);
  const profileLineRef = useRef<Cesium.Entity | null>(null);
  const lastError = useRef(0);
  const [analysisTool, setAnalysisTool] = useState<AnalysisTool>('off');
  const [pointInspection, setPointInspection] = useState<TerrainPointInspection | null>(null);
  const [profile, setProfile] = useState<TerrainProfilePoint[] | null>(null);
  const [profileStart, setProfileStart] = useState<{ longitude: number; latitude: number } | null>(null);
  const [toolNotice, setToolNotice] = useState('');

  useEffect(() => {
    if (!host.current) return;
    let viewer: Cesium.Viewer;
    let cancelled = false;
    try {
      viewer = new Cesium.Viewer(host.current, {
        animation: false,
        baseLayerPicker: false,
        baseLayer: false,
        fullscreenButton: false,
        geocoder: false,
        homeButton: false,
        infoBox: false,
        navigationHelpButton: false,
        sceneModePicker: false,
        selectionIndicator: false,
        timeline: false,
        terrainProvider: new Cesium.EllipsoidTerrainProvider(),
        requestRenderMode: false,
      });
    } catch (error) {
      onMapError(error instanceof Error ? error.message : 'The 3D scene could not be initialized in this browser.');
      return;
    }
    viewerRef.current = viewer;
    void createGlobalTerrainProvider().then((provider) => {
      if (cancelled || viewer.isDestroyed()) return;
      globalTerrainRef.current = provider;
      viewer.terrainProvider = provider;
      provider.errorEvent.addEventListener(() => {
        if (cancelled || viewer.isDestroyed() || viewer.terrainProvider !== provider) return;
        viewer.terrainProvider = new Cesium.EllipsoidTerrainProvider();
        const now = Date.now();
        if (now - lastError.current >= 8000) {
          lastError.current = now;
          propsRef.current.onMapError('Open elevation tiles failed; using a smooth globe. Your uploaded DEM remains available for local analysis.');
        }
      });
    }).catch(() => {
      if (!cancelled && !viewer.isDestroyed()) {
        propsRef.current.onMapError('3D terrain could not be initialized; the uploaded DEM workflow remains available.');
      }
    });
    viewer.scene.globe.baseColor = Cesium.Color.fromCssColorString(propsRef.current.theme === 'dark' ? '#101214' : '#e9efeb');
    viewer.scene.backgroundColor = Cesium.Color.fromCssColorString(propsRef.current.theme === 'dark' ? '#101214' : '#e9efeb');
    viewer.scene.globe.enableLighting = true;
    viewer.camera.setView({
      destination: Cesium.Cartesian3.fromDegrees(79.63, 21.106, 9000),
      orientation: { heading: 0, pitch: Cesium.Math.toRadians(-45), roll: 0 },
    });
    viewer.resolutionScale = Math.min(window.devicePixelRatio || 1, 1.5);

    const resizeObserver = new ResizeObserver(() => viewer.resize());
    resizeObserver.observe(host.current);
    const handleError = () => onMapError('The basemap could not be loaded. The uploaded elevation mesh remains the analysis surface.');
    try {
      const reportTileError = () => {
        if (Date.now() - lastError.current < 8000) return;
        lastError.current = Date.now();
        propsRef.current.onMapError('Basemap tiles are unavailable. The elevation mesh remains visible; try switching the basemap or check the network.');
      };
      imageryRef.current = viewer.imageryLayers.addImageryProvider(imageryProvider(propsRef.current.baseLayer, propsRef.current.theme, reportTileError));
      imageryRef.current.alpha = 1;
    } catch {
      handleError();
    }

    return () => {
      cancelled = true;
      resizeObserver.disconnect();
      if (!viewer.isDestroyed()) viewer.destroy();
      viewerRef.current = null;
      globalTerrainRef.current = null;
      meshRef.current = null;
      imageryRef.current = null;
      profileLineRef.current = null;
    };
  }, [onMapError]);

  useEffect(() => {
    setAnalysisTool('off');
    setToolCards({ surface: false, regions: false });
    setPointInspection(null);
    setProfile(null);
    setProfileStart(null);
    setToolNotice('');
    if (profileLineRef.current && viewerRef.current && !viewerRef.current.isDestroyed()) {
      viewerRef.current.entities.remove(profileLineRef.current);
      profileLineRef.current = null;
    }
  }, [analysis]);

  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed() || analysisTool === 'off' || !analysis) return;
    const handler = new Cesium.ScreenSpaceEventHandler(viewer.canvas);
    handler.setInputAction((event: { position: Cesium.Cartesian2 }) => {
      let worldPosition: Cesium.Cartesian3 | undefined;
      if (viewer.scene.pickPositionSupported) worldPosition = viewer.scene.pickPosition(event.position);
      worldPosition ??= viewer.camera.pickEllipsoid(event.position, viewer.scene.globe.ellipsoid) ?? undefined;
      if (!worldPosition) { setToolNotice('Click a visible point on the terrain.'); return; }
      const cartographic = Cesium.Cartographic.fromCartesian(worldPosition);
      const location = { longitude: Cesium.Math.toDegrees(cartographic.longitude), latitude: Cesium.Math.toDegrees(cartographic.latitude) };
      const cell = nearestGridCell(analysis, location.longitude, location.latitude);

      if (analysisTool === 'point') {
        if (!cell) {
          setPointInspection({ ...location, before: null, after: null, change: null, status: 'Outside DEM coverage' });
          setToolNotice('');
          return;
        }
        const before = sampleGrid(analysis.grid.before_elevation_m, cell.row, cell.col);
        const after = sampleGrid(analysis.grid.elevation_m, cell.row, cell.col);
        const change = hasPair ? sampleGrid(analysis.grid.change_m, cell.row, cell.col) : null;
        const threshold = analysis.metrics.min_change_threshold_m;
        const status = !hasPair ? (after === null ? 'NoData at this point' : 'Single DEM elevation')
          : change === null ? 'NoData / no common coverage'
            : change > threshold ? 'Potential cut · before higher'
              : change < -threshold ? 'Potential fill · after higher' : 'Within change threshold';
        setPointInspection({ ...location, before, after, change, status });
        setToolNotice('');
        return;
      }

      if (!cell) { setToolNotice('That point is outside the DEM. Click within the surface.'); return; }
      if (!profileStart) {
        setProfileStart(location);
        setToolNotice('Start point set. Click a second point to finish the profile.');
        return;
      }
      const start = Cesium.Cartographic.fromDegrees(profileStart.longitude, profileStart.latitude);
      const end = Cesium.Cartographic.fromDegrees(location.longitude, location.latitude);
      const geodesic = new Cesium.EllipsoidGeodesic(start, end);
      const horizontalDistance = geodesic.surfaceDistance;
      if (!Number.isFinite(horizontalDistance) || horizontalDistance < 1) {
        setToolNotice('Choose two points at least one metre apart.');
        return;
      }
      const coordinates = analysis.grid.coordinates;
      const cellDistances: number[] = [];
      if (coordinates[0]?.[0] && coordinates[0]?.[1]) {
        cellDistances.push(new Cesium.EllipsoidGeodesic(
          Cesium.Cartographic.fromDegrees(...coordinates[0][0]),
          Cesium.Cartographic.fromDegrees(...coordinates[0][1])).surfaceDistance);
      }
      if (coordinates[0]?.[0] && coordinates[1]?.[0]) {
        cellDistances.push(new Cesium.EllipsoidGeodesic(
          Cesium.Cartographic.fromDegrees(...coordinates[0][0]),
          Cesium.Cartographic.fromDegrees(...coordinates[1][0])).surfaceDistance);
      }
      const cellSize = Math.max(1, Math.min(...cellDistances.filter((distance) => distance > 0)));
      const sampleCount = Math.min(240, Math.max(2, Math.ceil(horizontalDistance / cellSize) + 1));
      const points: TerrainProfilePoint[] = [];
      for (let index = 0; index < sampleCount; index += 1) {
        const fraction = index / (sampleCount - 1);
        const point = geodesic.interpolateUsingFraction(fraction);
        const longitude = Cesium.Math.toDegrees(point.longitude);
        const latitude = Cesium.Math.toDegrees(point.latitude);
        const sampleCell = nearestGridCell(analysis, longitude, latitude);
        points.push({
          distanceM: horizontalDistance * fraction, longitude, latitude,
          before: sampleCell ? sampleGrid(analysis.grid.before_elevation_m, sampleCell.row, sampleCell.col) : null,
          after: sampleCell ? sampleGrid(analysis.grid.elevation_m, sampleCell.row, sampleCell.col) : null,
        });
      }
      setProfile(points);
      setProfileStart(null);
      setToolNotice('Profile complete. Click again to start another line.');
      if (profileLineRef.current) viewer.entities.remove(profileLineRef.current);
      const linePositions = points.filter((point) => point.after !== null)
        .map((point) => Cesium.Cartesian3.fromDegrees(point.longitude, point.latitude, point.after! + 0.5));
      if (linePositions.length >= 2) profileLineRef.current = viewer.entities.add({
        polyline: {
          positions: linePositions,
          width: 3,
          material: Cesium.Color.fromCssColorString('#42d9e8') ?? Cesium.Color.CYAN,
        },
      });
    }, Cesium.ScreenSpaceEventType.LEFT_CLICK);
    return () => handler.destroy();
  }, [analysis, analysisTool, hasPair, profileStart]);

  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;
    try {
      // Keep globe terrain and uploaded mesh as separate surfaces, but exaggerate
      // both with the same factor and DEM reference height so the map relief does
      // not appear vertically out of sync with the analysis surface.
      viewer.terrainProvider = globalTerrainRef.current ?? new Cesium.EllipsoidTerrainProvider();
      const referenceHeight = analysis ? elevationSamples(analysis, mode).min : 0;
      viewer.scene.verticalExaggeration = analysis ? exaggeration : 1;
      viewer.scene.verticalExaggerationRelativeHeight = referenceHeight;
      viewer.scene.globe.depthTestAgainstTerrain = !(analysis && showDem);
      viewer.scene.requestRender();
    } catch (error) {
      onMapError(error instanceof Error ? `Could not build 3D terrain context: ${error.message}` : 'Could not build 3D terrain context.');
      viewer.terrainProvider = new Cesium.EllipsoidTerrainProvider();
    }
  }, [analysis, mode, exaggeration, showDem, onMapError]);

  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;
    if (meshRef.current) {
      viewer.scene.primitives.remove(meshRef.current);
      meshRef.current = null;
    }
    if (showDem && analysis) {
      try {
        meshRef.current = makeMesh(analysis, mode, exaggeration, opacity) ?? null;
        if (meshRef.current) viewer.scene.primitives.add(meshRef.current);
        viewer.scene.requestRender();
      } catch (error) {
        onMapError(error instanceof Error ? `Could not render the elevation mesh: ${error.message}` : 'Could not render this elevation mesh.');
      }
    }
  }, [analysis, mode, exaggeration, opacity, showDem, onMapError]);

  // Fit once when the underlying analysis changes; view-mode and opacity updates must not move the camera.
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed() || !analysis) return;
    const points = analysis.grid.coordinates.flat().filter((point): point is [number, number] => !!point && Number.isFinite(point[0]) && Number.isFinite(point[1]));
    if (!points.length) return;
    const xs = points.map((point) => point[0]), ys = points.map((point) => point[1]);
    const west = Math.min(...xs), east = Math.max(...xs), south = Math.min(...ys), north = Math.max(...ys);
    const range = Math.max((east - west) * 111_000, (north - south) * 111_000) * 1.6;
    // Aim at the surface itself: a tilted camera placed straight above it would look past it to the north.
    const centre = Cesium.Cartesian3.fromDegrees((west + east) / 2, (south + north) / 2, elevationSamples(analysis, 'after').min);
    viewer.camera.flyToBoundingSphere(new Cesium.BoundingSphere(centre, 1), {
      offset: new Cesium.HeadingPitchRange(0, Cesium.Math.toRadians(-37), range), duration: 0.8,
    });
  }, [analysis]);

  const focusSurfaceRef = useRef({ analysis, mode, exaggeration });
  focusSurfaceRef.current = { analysis, mode, exaggeration };
  const outlineRefs = useRef<Cesium.Entity[]>([]);
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;
    outlineRefs.current.forEach((e) => viewer.entities.remove(e));
    outlineRefs.current = [];
    for (const o of outlines ?? []) {
      const color = Cesium.Color.fromCssColorString(o.color);
      o.rings.forEach((ring, i) => {
        if (ring.length < 2) return;
        const { clamp, positions } = outlinePositions(ring, showDem ? analysis : null, mode, exaggeration);
        const material = o.dashed ? new Cesium.PolylineDashMaterialProperty({ color, dashLength: 14 }) : new Cesium.ColorMaterialProperty(color);
        outlineRefs.current.push(viewer.entities.add({ id: `outline:${o.id}#${i}`, polyline: {
          positions, width: 3, clampToGround: clamp, arcType: clamp ? Cesium.ArcType.GEODESIC : Cesium.ArcType.NONE, material,
          ...(clamp ? {} : { depthFailMaterial: new Cesium.ColorMaterialProperty(color.withAlpha(0.45)) }) } }));
      });
    }
    viewer.scene.requestRender();
  }, [outlines, analysis, mode, exaggeration, showDem]);

  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed() || !focusCoordinate) return;
    // Aim at the drawn surface, not sea level: high ground would otherwise push the patch out of view.
    const { analysis: shown, mode: surface, exaggeration: factor } = focusSurfaceRef.current;
    const cell = shown && nearestGridCell(shown, focusCoordinate.longitude, focusCoordinate.latitude);
    const { source, min } = shown ? elevationSamples(shown, surface) : { source: [], min: 0 };
    const ground = cell ? min + ((sampleGrid(source, cell.row, cell.col) ?? min) - min) * factor : 0;
    const target = Cesium.Cartesian3.fromDegrees(focusCoordinate.longitude, focusCoordinate.latitude, ground);
    viewer.camera.flyToBoundingSphere(new Cesium.BoundingSphere(target, 1), {
      offset: new Cesium.HeadingPitchRange(0, Cesium.Math.toRadians(-48), focusCoordinate.height), duration: 0.7,
    });
  }, [focusCoordinate]);

  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;
    try {
      if (imageryRef.current) viewer.imageryLayers.remove(imageryRef.current, true);
      const reportTileError = () => {
        if (Date.now() - lastError.current < 8000) return;
        lastError.current = Date.now();
        onMapError('Selected basemap tiles are unavailable. The elevation mesh remains visible; try the other basemap.');
      };
      viewer.scene.globe.baseColor = Cesium.Color.fromCssColorString(theme === 'dark' ? '#101214' : '#e9efeb');
      viewer.scene.backgroundColor = Cesium.Color.fromCssColorString(theme === 'dark' ? '#101214' : '#e9efeb');
      imageryRef.current = viewer.imageryLayers.addImageryProvider(imageryProvider(baseLayer, theme, reportTileError));
    } catch {
      onMapError('Selected basemap could not be initialized. Try the other basemap; your elevation mesh is still shown.');
    }
  }, [baseLayer, theme, onMapError]);

  const setPitch = (pitch: number) => {
    const viewer = viewerRef.current;
    if (!viewer) return;
    viewer.camera.flyTo({
      destination: viewer.camera.positionWC,
      orientation: { heading: viewer.camera.heading, pitch: Cesium.Math.toRadians(pitch), roll: 0 },
      duration: 0.45,
    });
  };
  const clearProfile = () => {
    if (profileLineRef.current && viewerRef.current && !viewerRef.current.isDestroyed()) {
      viewerRef.current.entities.remove(profileLineRef.current);
      profileLineRef.current = null;
    }
    setProfile(null);
    setProfileStart(null);
    setToolNotice('Click a start point, then an end point on the DEM.');
  };
  const closePointTool = () => {
    setAnalysisTool('off');
    setPointInspection(null);
    setToolNotice('');
  };
  const closeProfileTool = () => {
    if (profileLineRef.current && viewerRef.current && !viewerRef.current.isDestroyed()) {
      viewerRef.current.entities.remove(profileLineRef.current);
      profileLineRef.current = null;
    }
    setAnalysisTool('off');
    setProfile(null);
    setProfileStart(null);
    setToolNotice('');
  };
  const sharedElevationRange = analysis ? elevationSamples(analysis, mode) : null;
  const profileValues = profile?.flatMap((point) => hasPair ? [point.before, point.after] : [point.after])
    .filter((value): value is number => value !== null && value !== undefined && Number.isFinite(value)) ?? [];
  const profileMin = profileValues.length ? Math.min(...profileValues) : 0;
  const profileMax = profileValues.length ? Math.max(...profileValues) : 1;
  const verticalUnits = analysis ? elevationUnitLabel(analysis) : 'source units';

  return <div className="terrain-map-wrap" id="terrain-map-target">
    <div className="cesium-terrain-map" ref={host} aria-label="Interactive Cesium 3D elevation comparison scene. Use mouse or touch to pan, zoom, and rotate." role="region" tabIndex={0} />
    <div className="map-control-stack" aria-label={t('map_display_controls')}
      onPointerDown={(event) => event.stopPropagation()} onPointerMove={(event) => event.stopPropagation()}
      onPointerUp={(event) => event.stopPropagation()} onMouseDown={(event) => event.stopPropagation()}
      onMouseMove={(event) => event.stopPropagation()} onMouseUp={(event) => event.stopPropagation()}
      onTouchStart={(event) => event.stopPropagation()} onTouchMove={(event) => event.stopPropagation()}
      onTouchEnd={(event) => event.stopPropagation()} onWheel={(event) => event.stopPropagation()}>
      <div className="terrain-map-toolbar" role="toolbar" aria-label="Terrain map tools">
        <Popover.Root open={openTool === 'map'} onOpenChange={(open) => setOpenTool(open ? 'map' : null)}>
          <Popover.Trigger asChild><Button className="terrain-tool-button" variant="outline" aria-label={t('basemap')} title={t('basemap')}><Layers3 size={15} /></Button></Popover.Trigger>
          <Popover.Portal><Popover.Content className="terrain-tool-popover" side="left" align="start" sideOffset={10}>
            <div className="terrain-popover-heading">{t('basemap')}</div>
            <div className="terrain-popover-actions" role="group" aria-label={t('basemap')}>
              <Button variant={baseLayer === 'theme' ? 'primary' : 'outline'} aria-pressed={baseLayer === 'theme'} onClick={() => onBasemapChange('theme')}>{t('basemap_streets')}</Button>
              <Button variant={baseLayer === 'satellite' ? 'primary' : 'outline'} aria-pressed={baseLayer === 'satellite'} onClick={() => onBasemapChange('satellite')}>{t('basemap_satellite')}</Button>
            </div>
            <span className="map-theme-note">{t('basemap_streets_note')}</span>
          </Popover.Content></Popover.Portal>
        </Popover.Root>
        <Popover.Root open={openTool === 'view'} onOpenChange={(open) => setOpenTool(open ? 'view' : null)}>
          <Popover.Trigger asChild><Button className="terrain-tool-button" variant="outline" aria-label="View controls" title="View controls"><Compass size={15} /></Button></Popover.Trigger>
          <Popover.Portal><Popover.Content className="terrain-tool-popover" side="left" align="start" sideOffset={10}>
            <div className="terrain-popover-heading">View controls</div>
            <div className="pitch-switch"><Button variant="outline" onClick={() => setPitch(-90)}>{t('top_view')}</Button><Button variant="outline" onClick={() => setPitch(-37)}>{t('three_d_view')}</Button></div>
          </Popover.Content></Popover.Portal>
        </Popover.Root>
        <Button className="terrain-tool-button" variant={toolCards.surface ? 'primary' : 'outline'}
          disabled={!analysis} aria-label="Surface display tools" title="Surface display tools"
          onClick={() => setToolCards((current) => ({ ...current, surface: !current.surface }))}><Mountain size={15} /></Button>
        <Button className="terrain-tool-button" variant={toolCards.regions ? 'primary' : 'outline'}
          disabled={!analysis || !hasPair || !analysis.regions || isDemo} aria-label="Candidate cut and fill regions"
          title="Candidate cut and fill regions"
          onClick={() => setToolCards((current) => ({ ...current, regions: !current.regions }))}><MapPinned size={15} /></Button>
        <Button className="terrain-tool-button" variant={analysisTool === 'point' ? 'primary' : 'outline'}
          disabled={!analysis || !showDem} aria-pressed={analysisTool === 'point'} title="Inspect a DEM point"
          aria-label="Inspect a DEM point" onClick={() => {
            if (analysisTool === 'point') closePointTool();
            else {
              closeProfileTool();
              setAnalysisTool('point'); setPointInspection(null);
              setToolNotice('Click a point on the DEM to inspect its values.');
            }
          }}><Crosshair size={15} /></Button>
        <Button className="terrain-tool-button" variant={analysisTool === 'profile' ? 'primary' : 'outline'}
          disabled={!analysis || !showDem} aria-pressed={analysisTool === 'profile'} title="Draw an elevation profile"
          aria-label="Draw an elevation profile" onClick={() => {
            if (analysisTool === 'profile') closeProfileTool();
            else {
              closePointTool();
              setAnalysisTool('profile'); setProfile(null); setProfileStart(null);
              setToolNotice('Click a start point, then an end point on the DEM.');
            }
          }}><Activity size={15} /></Button>
      </div>
    </div>
    {toolCards.surface && analysis && <SurfaceDisplayToolCard mode={mode} hasPair={hasPair}
      onModeChange={onModeChange} onClose={() => setToolCards((current) => ({ ...current, surface: false }))} />}
    {toolCards.regions && analysis && <CandidateRegionsToolCard analysis={analysis} candidates={candidateRegions}
      filtered={filteredRegions} matchingCount={matchingRegionCount} minAreaHa={minRegionAreaHa}
      minExcessDepth={minRegionExcessDepth} onAreaChange={onMinRegionAreaChange}
      onDepthChange={onMinRegionDepthChange} onFocus={onFocusRegion}
      onClose={() => setToolCards((current) => ({ ...current, regions: false }))} />}
    {analysisTool === 'point' && analysis && showDem && <PointInspectionToolCard inspection={pointInspection}
      notice={toolNotice} hasPair={hasPair} verticalUnits={verticalUnits} onClose={closePointTool} />}
    {analysisTool === 'profile' && analysis && showDem && <ElevationProfileToolCard profile={profile}
      notice={toolNotice} hasPair={hasPair} min={profileMin} max={profileMax} verticalUnits={verticalUnits}
      onClear={clearProfile} onClose={closeProfileTool} />}
    {analysis && showDem && <div className="terrain-interpretation-stack" aria-label="Terrain legend and inspection tools"
      onPointerDown={(event) => event.stopPropagation()} onPointerUp={(event) => event.stopPropagation()}
      onMouseDown={(event) => event.stopPropagation()} onMouseUp={(event) => event.stopPropagation()}
      onTouchStart={(event) => event.stopPropagation()} onWheel={(event) => event.stopPropagation()}>
      <section className="terrain-legend" aria-live="polite">
        {mode === 'change' && hasPair ? <>
          <b>Change heatmap · Before − After</b>
          <p>Before − After: positive = potential cut; negative = potential fill. Changes within the applied {analysis.metrics.min_change_threshold_m.toFixed(2)} {verticalUnits} threshold are neutral.</p>
          <div className="terrain-legend-group"><span>Potential cut · before higher</span><div className="terrain-legend-steps">
            {CUT.map((color, index) => <div key={color}><i style={{ backgroundColor: color }} /><small>{['0–<1', '1–<3', '3–<7', '≥7'][index]}</small></div>)}
          </div></div>
          <div className="terrain-legend-group"><span>Potential fill · after higher</span><div className="terrain-legend-steps">
            {FILL.map((color, index) => <div key={color}><i style={{ backgroundColor: color }} /><small>{['0–<1', '1–<3', '3–<7', '≥7'][index]}</small></div>)}
          </div></div>
          <div className="terrain-legend-foot"><i className="terrain-legend-neutral" />Within threshold <i className="terrain-legend-nodata" />NoData</div>
          <small className="terrain-legend-caveat">Color bands show amount beyond the threshold ({verticalUnits}). Verify vertical reference and co-registration; change is preliminary.</small>
        </> : mode === 'slope' ? <>
          <b>Apparent slope · After surface</b>
          <p>Angle derived from neighboring elevation samples; color classes are in degrees.</p>
          <div className="terrain-elevation-ramp" style={{ background: `linear-gradient(90deg, ${SLOPE_RAMP.join(', ')})` }} />
          <div className="terrain-ramp-labels"><span>0°</span><span>40°+</span></div>
          <small className="terrain-legend-caveat">Slope assumes elevation units are compatible with the projected metre grid. Verify vertical units and datum; values are screening estimates.</small>
        </> : mode === 'hillshade' ? <>
          <b>Hillshade · After surface</b>
          <p>Grayscale relief under simulated northwest light (315° azimuth, 45° altitude).</p>
          <div className="terrain-elevation-ramp" style={{ background: 'linear-gradient(90deg, #000000, #ffffff)' }} />
          <div className="terrain-ramp-labels"><span>Shadow</span><span>Lit</span></div>
          <small className="terrain-legend-caveat">Display-only shading; it does not alter elevations or indicate extraction.</small>
        </> : <>
          <b>{mode === 'before' ? 'Before surface' : 'After surface'} · elevation</b>
          <p>Color shows raster elevation, not change. Before and After share this scale.</p>
          <div className="terrain-elevation-ramp" style={{ background: `linear-gradient(90deg, ${ELEVATION.join(', ')})` }} />
          <div className="terrain-ramp-labels"><span>{sharedElevationRange?.min.toFixed(1)} {verticalUnits}</span><span>{sharedElevationRange?.max.toFixed(1)} {verticalUnits}</span></div>
          <small className="terrain-legend-caveat">Verify source vertical units and datum before interpreting heights.</small>
        </>}
      </section>


    </div>}
    {isDemo && <span className="map-demo-tag">Illustrative synthetic DEM</span>}
  </div>;
}
