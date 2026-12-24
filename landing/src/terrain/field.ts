/**
 * Procedural mining landscape. Pure math with no Three.js dependency, so the
 * same terrain drives the WebGL scenes and the 2D map used without WebGL.
 *
 * The site is fictional: it stands in for a river-side lease and is not a
 * survey of any real location.
 */

export interface Region {
  cx: number;
  cz: number;
  rx: number;
  rz: number;
  phase: number;
}

/** How far each activity has progressed (0 = untouched, 1 = latest survey). */
export interface SiteState {
  mainPit: number;
  excursion: number;
  westPit: number;
  sand: number;
  works: number;
}

export interface Extent {
  minX: number;
  maxX: number;
  minZ: number;
  maxZ: number;
}

export const NATURAL: SiteState = { mainPit: 0, excursion: 0, westPit: 0, sand: 0.42, works: 0 };
export const EARLIER: SiteState = { mainPit: 0.76, excursion: 0.4, westPit: 0, sand: 0.5, works: 0.8 };
export const LATEST: SiteState = { mainPit: 1, excursion: 1, westPit: 1, sand: 1, works: 1 };

const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
const clamp01 = (v: number) => (v < 0 ? 0 : v > 1 ? 1 : v);
const smooth = (a: number, b: number, v: number) => {
  const t = clamp01((v - a) / (b - a));
  return t * t * (3 - 2 * t);
};

function hash(ix: number, iz: number): number {
  let h = Math.imul(ix, 374761393) + Math.imul(iz, 668265263);
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967295;
}

export function noise(x: number, z: number): number {
  const ix = Math.floor(x);
  const iz = Math.floor(z);
  const fx = x - ix;
  const fz = z - iz;
  const ux = fx * fx * (3 - 2 * fx);
  const uz = fz * fz * (3 - 2 * fz);
  return lerp(
    lerp(hash(ix, iz), hash(ix + 1, iz), ux),
    lerp(hash(ix, iz + 1), hash(ix + 1, iz + 1), ux),
    uz,
  );
}

function fbm(x: number, z: number, octaves: number): number {
  let sum = 0;
  let amp = 0.5;
  for (let i = 0; i < octaves; i++) {
    sum += amp * noise(x, z);
    // Rotate each octave so lattice artefacts do not line up.
    const nx = x * 1.62 + z * 1.18 + 7.3;
    z = z * 1.62 - x * 1.18 + 3.1;
    x = nx;
    amp *= 0.5;
  }
  return sum;
}

function ridged(x: number, z: number, octaves: number): number {
  let sum = 0;
  let amp = 0.5;
  for (let i = 0; i < octaves; i++) {
    const n = 1 - Math.abs(noise(x, z) * 2 - 1);
    sum += amp * n * n;
    const nx = x * 1.55 + z * 1.2 + 11.7;
    z = z * 1.55 - x * 1.2 + 5.2;
    x = nx;
    amp *= 0.48;
  }
  return sum;
}

export const riverZ = (x: number) => 12 + 4.5 * Math.sin(x * 0.075 + 0.6) + 2 * Math.sin(x * 0.17);
export const riverHalfWidth = (x: number) => 2.7 + 0.7 * Math.sin(x * 0.11 + 1);

export const REGIONS = {
  mainPit: { cx: 4.5, cz: -7, rx: 8.4, rz: 7, phase: 0.4 },
  excursion: { cx: 15.6, cz: -8.6, rx: 5, rz: 4.4, phase: 2.1 },
  westPit: { cx: -19, cz: -5.5, rx: 5.2, rz: 4, phase: 4.0 },
  sandWest: { cx: -7.5, cz: riverZ(-7.5) - 1.1, rx: 6.4, rz: 2.3, phase: 1.2 },
  sandEast: { cx: 25, cz: riverZ(25) + 0.9, rx: 5.6, rz: 2.2, phase: 3.3 },
} satisfies Record<string, Region>;

export type RegionId = keyof typeof REGIONS;

/** Registered lease corners. The excursion pit lies outside the east edge. */
export const LEASE: ReadonlyArray<readonly [number, number]> = [
  [-6.5, -16.5],
  [11.2, -17.4],
  [12.4, 1.2],
  [-5.4, 2.4],
];

const lobes = (theta: number, phase: number) =>
  1 + 0.09 * Math.sin(2 * theta + phase) + 0.07 * Math.sin(3 * theta + phase * 1.7) + 0.03 * Math.sin(7 * theta + phase * 3);

function regionSdf(r: Region, x: number, z: number, scale: number): number {
  if (scale <= 0.01) return 40;
  const qx = (x - r.cx) / (r.rx * scale);
  const qz = (z - r.cz) / (r.rz * scale);
  const rho = Math.hypot(qx, qz);
  return (rho - lobes(Math.atan2(qz, qx), r.phase)) * Math.min(r.rx, r.rz) * scale;
}

/** Closed outline of a region, grown outward by `pad`. */
export function regionOutline(r: Region, scale: number, pad: number, count: number): Array<[number, number]> {
  const s = Math.max(scale, 0.02);
  return Array.from({ length: count }, (_, i) => {
    const t = (i / count) * Math.PI * 2;
    const f = lobes(t, r.phase);
    return [r.cx + (r.rx * s * f + pad) * Math.cos(t), r.cz + (r.rz * s * f + pad) * Math.sin(t)];
  });
}

const ROAD: ReadonlyArray<readonly [number, number]> = [
  [-19, -1.5], [-12, 1.6], [-6, 4.6], [3, 4.4], [11, 3.6], [17.5, 0], [27, -2.4], [38, -1], [52, -3],
];

function roadDistance(x: number, z: number): number {
  let best = 1e9;
  for (let i = 0; i < ROAD.length - 1; i++) {
    const [ax, az] = ROAD[i];
    const [bx, bz] = ROAD[i + 1];
    const dx = bx - ax;
    const dz = bz - az;
    const t = clamp01(((x - ax) * dx + (z - az) * dz) / (dx * dx + dz * dz));
    best = Math.min(best, Math.hypot(x - ax - dx * t, z - az - dz * t));
  }
  return best;
}

const HEAPS = [
  { x: -10.4, z: -12.6, r: 2.6, h: 1.8 },
  { x: -9.6, z: -8, r: 2, h: 1.3 },
  { x: 20.5, z: -2.6, r: 2.3, h: 1.4 },
  { x: -25.5, z: -2.8, r: 2, h: 1.1 },
];

export function naturalHeight(x: number, z: number): number {
  const range = smooth(-17, -33, z + 3 * Math.sin(x * 0.09));
  const hills = ridged(x * 0.055 + 3, z * 0.06 + 9, 5) * 15 * range;
  const front = smooth(24, 34, z) * fbm(x * 0.09, z * 0.09, 4) * 6;
  const rolling = fbm(x * 0.11 + 20, z * 0.11, 5) * 2.6 + 0.35;
  const d = Math.abs(z - riverZ(x)) - riverHalfWidth(x);
  const bank = smooth(-0.4, 6.5, d);
  return lerp(-0.55, rolling + hills + front, bank * (0.35 + 0.65 * bank));
}

const PITS: ReadonlyArray<{ id: RegionId & keyof SiteState; depth: number; benches: number }> = [
  { id: 'mainPit', depth: 4.6, benches: 5 },
  { id: 'excursion', depth: 2.9, benches: 3 },
  { id: 'westPit', depth: 2.5, benches: 3 },
];

export interface SiteSample {
  height: number;
  river: number;
  pit: number;
  sand: number;
  works: number;
}

/** Height plus signed distances (negative inside) to each surface type. */
export function sampleSite(x: number, z: number, state: SiteState, natural = naturalHeight(x, z)): SiteSample {
  let h = natural;
  const river = Math.abs(z - riverZ(x)) - riverHalfWidth(x);

  let works = 40;
  if (state.works > 0) {
    works = roadDistance(x, z) - 0.42;
    for (const heap of HEAPS) {
      const d = Math.hypot(x - heap.x, z - heap.z);
      const r = heap.r * state.works;
      if (d < r * 1.6) h += heap.h * state.works * Math.exp(-(d * d) / (r * r * 0.5)) * (0.8 + 0.4 * noise(x * 1.7, z * 1.7));
      works = Math.min(works, d - r);
    }
  }

  let pit = 40;
  for (const { id, depth, benches } of PITS) {
    const scale = state[id];
    const region = REGIONS[id];
    const d = regionSdf(region, x, z, scale);
    pit = Math.min(pit, d);
    if (d < 0.6) {
      const t = clamp01(-d / (Math.min(region.rx, region.rz) * scale * 0.82)) * benches;
      const step = Math.floor(t);
      const bench = Math.min(1, (step + smooth(0.0, 0.42, t - step)) / benches);
      const rim = 1.1 + 0.25 * noise(x * 0.3, z * 0.3);
      h = lerp(h, rim, smooth(0.6, -1.2, d));
      h -= bench * depth * scale;
    }
  }

  const sand = Math.min(
    regionSdf(REGIONS.sandWest, x, z, state.sand),
    regionSdf(REGIONS.sandEast, x, z, state.sand),
  );
  if (sand < 0) h = Math.max(h, -0.5 + 0.62 * smooth(0, -1.3, sand) + 0.12 * noise(x * 1.4, z * 1.4));

  return { height: h, river, pit, sand, works };
}

export interface FieldData {
  cols: number;
  rows: number;
  extent: Extent;
  /** height in state A, height in state B */
  heights: Float32Array;
  /** normal.xz for A, normal.xz for B */
  normals: Float32Array;
  /** baked sun visibility for A and B */
  light: Float32Array;
  /** river, pit, sand, works distances */
  masksA: Float32Array;
  masksB: Float32Array;
}

/** Direction towards the sun. Low and from the back left, to carve relief. */
export const SUN: readonly [number, number, number] = [-0.66, 0.5, -0.56];

export function buildField(extent: Extent, cols: number, rows: number, a: SiteState, b: SiteState): FieldData {
  const n = cols * rows;
  const heights = new Float32Array(n * 2);
  const normals = new Float32Array(n * 4);
  const light = new Float32Array(n * 2);
  const masksA = new Float32Array(n * 4);
  const masksB = new Float32Array(n * 4);
  const dx = (extent.maxX - extent.minX) / (cols - 1);
  const dz = (extent.maxZ - extent.minZ) / (rows - 1);

  for (let j = 0, i = 0; j < rows; j++) {
    const z = extent.minZ + j * dz;
    for (let c = 0; c < cols; c++, i++) {
      const x = extent.minX + c * dx;
      const base = naturalHeight(x, z);
      const sa = sampleSite(x, z, a, base);
      const sb = sampleSite(x, z, b, base);
      heights[i * 2] = sa.height;
      heights[i * 2 + 1] = sb.height;
      masksA.set([sa.river, sa.pit, sa.sand, sa.works], i * 4);
      masksB.set([sb.river, sb.pit, sb.sand, sb.works], i * 4);
    }
  }

  const stepLength = Math.max(dx, dz) * 1.5;
  const flat = Math.hypot(SUN[0], SUN[2]);
  const marchC = (SUN[0] / flat) * (stepLength / dx);
  const marchR = (SUN[2] / flat) * (stepLength / dz);
  const rise = (SUN[1] / flat) * stepLength;

  for (let s = 0; s < 2; s++) {
    const at = (c: number, r: number) =>
      heights[(Math.min(rows - 1, Math.max(0, r)) * cols + Math.min(cols - 1, Math.max(0, c))) * 2 + s];
    for (let r = 0, i = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++, i++) {
        const nx = (at(c - 1, r) - at(c + 1, r)) / (2 * dx);
        const nz = (at(c, r - 1) - at(c, r + 1)) / (2 * dz);
        const len = Math.hypot(nx, 1, nz);
        normals[i * 4 + s * 2] = nx / len;
        normals[i * 4 + s * 2 + 1] = nz / len;

        const h = heights[i * 2 + s];
        let blocked = 0;
        for (let k = 1; k <= 22; k++) {
          const cc = Math.round(c + marchC * k);
          const rr = Math.round(r + marchR * k);
          if (cc < 0 || rr < 0 || cc >= cols || rr >= rows) break;
          blocked = Math.max(blocked, (heights[(rr * cols + cc) * 2 + s] - h - rise * k) / (0.25 + 0.05 * k));
        }
        light[i * 2 + s] = 1 - clamp01(blocked);
      }
    }
  }

  return { cols, rows, extent, heights, normals, light, masksA, masksB };
}

/** Surface height for draping overlays, never below the water line. */
export const drapeHeight = (x: number, z: number, state: SiteState) =>
  Math.max(-0.5, sampleSite(x, z, state).height);
