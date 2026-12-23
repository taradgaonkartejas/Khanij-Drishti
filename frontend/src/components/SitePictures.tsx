import { useEffect, useRef, useState, type PointerEvent } from 'react';
import { AlertTriangle, CheckCircle2, Truck, ZoomOut } from 'lucide-react';
import type { Polygon } from 'geojson';
import { beforeAfterApi, type BeforeAfterSite, type VehicleType } from '../api';
import { useI18n } from '../i18n';
import { GeoCanvas, GeoImage, GeoPath, ScaleBar, useProj, type Bounds } from './GeoCanvas';

const TYPES: VehicleType[] = ['digger', 'truck', 'loader', 'boat'];
let cache: Promise<BeforeAfterSite[]> | null = null;

/** The place behind a picture alert. `undefined` while loading, `null` when its pictures are not on this computer. */
export function useSite(id: string | undefined): BeforeAfterSite | null | undefined {
  const [site, setSite] = useState<BeforeAfterSite | null | undefined>(undefined);
  useEffect(() => {
    if (!id) return;
    let live = true;
    cache ??= beforeAfterApi.sites().then((r) => r.sites);
    cache.then((all) => { if (live) setSite(all.find((s) => s.id === id) ?? null); })
      .catch(() => { cache = null; if (live) setSite(null); });
    return () => { live = false; };
  }, [id]);
  return site;
}

export const isOutside = (d: { area_ha: number; outside_ha: number }) => d.outside_ha > d.area_ha / 2;
export const boxOf = (g: Polygon): Bounds => {
  const x = g.coordinates[0].map((c) => c[0]), y = g.coordinates[0].map((c) => c[1]);
  return [Math.min(...x), Math.min(...y), Math.max(...x), Math.max(...y)];
};
export const middleOf = (g: Polygon): [number, number] => { const b = boxOf(g); return [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]; };
/** Where an officer should look or go first: the largest digging outside the lease line, else the largest. */
export const mainDigging = (s: BeforeAfterSite) => [...s.digging].sort((a, b) => b.outside_ha - a.outside_ha)[0] ?? null;

export function usePlaceName() {
  const { t, lang } = useI18n();
  return (id: string | undefined, name: string | undefined) => (lang === 'mr' && id ? t(`ba_name_${id}` as never) : '') || name || '';
}

export function Tag({ geometry, text, below }: { geometry: Polygon; text: string; below?: boolean }) {
  const p = useProj();
  const b = boxOf(geometry);
  const half = text.length * 6.5 + 8;   // keep the whole word inside the picture
  return <text className={`ba-tag ${below ? 'lease' : ''}`} x={Math.min(Math.max(p.x((b[0] + b[2]) / 2), half), p.w - half)} y={below ? Math.min(p.y(b[1]), p.h) - 14 : Math.max(p.y(b[3]) - 7, 24)} textAnchor="middle">{text}</text>;
}

/** Grow a small box to a view with the same shape as the whole picture, and keep it inside the picture. */
function zoomTo(geometry: Polygon, full: Bounds, share: number): Bounds {
  const b = boxOf(geometry);
  const f = Math.min(1, Math.max(share, 2.2 * (b[2] - b[0]) / (full[2] - full[0]), 2.2 * (b[3] - b[1]) / (full[3] - full[1])));
  const w = (full[2] - full[0]) * f, h = (full[3] - full[1]) * f;
  const x = Math.min(Math.max((b[0] + b[2] - w) / 2, full[0]), full[2] - w);
  const y = Math.min(Math.max((b[1] + b[3] - h) / 2, full[1]), full[3] - h);
  return [x, y, x + w, y + h];
}

/** Before and after of one place, with the lease line, the suspected digging and (river sand) the vehicles. */
export default function SitePictures({ site, plain }: { site: BeforeAfterSite; plain?: boolean }) {
  const { t, lang } = useI18n();
  // Start with the divider left of every suspected digging, so none is hidden under the "before" half.
  const start = Math.max(6, Math.min(50, ...site.digging.map((d) => (boxOf(d.geometry)[0] - site.bounds[0]) / (site.bounds[2] - site.bounds[0]) * 100 - 3)));
  const [split, setSplit] = useState(start);
  const [marks, setMarks] = useState(true);
  const [picked, setPicked] = useState<string | null>(null);
  const stage = useRef<HTMLDivElement>(null);
  const drag = (e: PointerEvent) => {
    const r = stage.current?.querySelector('svg')?.getBoundingClientRect();
    if (r && (e.type === 'pointerdown' || e.buttons === 1)) setSplit(Math.round(Math.min(100, Math.max(0, (e.clientX - r.left) / r.width * 100))));
  };
  const items = [
    ...site.digging.map((d, i) => ({ key: `d${i}`, geometry: d.geometry, label: `${t('ba_digging')} ${i + 1}`, out: isOutside(d), type: null as VehicleType | null })),
    ...site.vehicles.map((v, i) => ({ key: `v${i}`, geometry: v.geometry, label: t(`ba_${v.type}`), out: false, type: v.type as VehicleType | null }))];
  const pick = items.find((i) => i.key === picked);
  const view = pick ? zoomTo(pick.geometry, site.bounds, site.kind === 'sand' ? .22 : .3) : site.bounds;
  const cut = split * 10;
  const dated = (p: BeforeAfterSite['before']) => p.date && !p.simulated
    ? ` · ${new Date(`${p.date}T00:00:00`).toLocaleDateString(lang === 'mr' ? 'mr-IN' : 'en-IN', { month: 'long', year: 'numeric' })}` : '';
  const line = t(site.lease.demo ? 'lease_line' : 'mapped_line');
  const outside = items.some((i) => i.out);
  const clip = `ba-after-${site.id}`;
  return <section className="before-after" aria-label={t('ba_title')}>
    {!plain && <p className={`ba-answer ${items.length ? 'suspected' : ''}`}>{items.length ? <AlertTriangle aria-hidden /> : <CheckCircle2 aria-hidden />}
      <span>{t(!items.length ? 'ba_none' : outside ? (site.kind === 'sand' ? 'ba_answer_sand' : site.lease.demo ? 'ba_answer_mine' : 'ba_answer_mapped') : 'ba_answer_inside')}</span></p>}
    <div className="ba-layout">
      <div className="ba-main">
        <div className="pane ba-stage" ref={stage} onPointerDown={drag} onPointerMove={drag}>
          <GeoCanvas bounds={view} label={`${site.name}: ${t('ba_title')}`}>
            <defs><clipPath id={clip}><rect x={cut} y={0} width={1000 - cut} height={3000} /></clipPath></defs>
            <GeoImage href={beforeAfterApi.photo(site.before.photo)} bounds={site.bounds} />
            <g clipPath={`url(#${clip})`}><GeoImage href={beforeAfterApi.photo(site.after.photo)} bounds={site.bounds} /></g>
            <GeoPath geometry={site.lease.geometry} className="ba-lease under" />
            <GeoPath geometry={site.lease.geometry} className="ba-lease" title={t('lease_boundary')} />
            {marks && <g clipPath={`url(#${clip})`}>{items.map((i) => <g key={i.key} className={i.key === picked ? 'picked' : ''}>
              <GeoPath geometry={i.geometry} className={`ba-mark ${i.type ?? (i.out ? 'digging out' : 'digging')}`} title={i.label} />
</g>)}</g>}
            {marks && items.filter((i) => (pick ? i.key === picked : !i.type) && (middleOf(i.geometry)[0] - view[0]) / (view[2] - view[0]) * 100 > split)
              .map((i) => <Tag key={i.key} geometry={i.geometry} text={!pick && site.digging.length > 4 ? i.label.split(' ').pop()! : i.label} />)}
            {!pick && <Tag geometry={site.lease.geometry} text={line} below />}
            <line className="ba-line" x1={cut} x2={cut} y1={0} y2={3000} />
            <ScaleBar bounds={view} />
          </GeoCanvas>
          <span className="ba-side left">{t('before')}{dated(site.before)}</span>
          <span className="ba-side right">{t('after')}{dated(site.after)}</span>
        </div>
        <label className="ba-slide"><span>{t('before')}</span><input type="range" min={0} max={100} value={100 - split} aria-label={t('swipe')}
          onChange={(e) => setSplit(100 - +e.target.value)} /><span>{t('after')}</span></label>
      </div>
      <aside className="pane ba-list">
        <label className="ba-check"><input type="checkbox" checked={marks} onChange={(e) => setMarks(e.target.checked)} />{t('ba_show_marks')}</label>
        <p className="ba-key"><i className="lease" />{line}</p>
        {!site.lease.demo && <p className="hs-hint">{t('mapped_line_note')}</p>}
        <h2>{t('ba_look')}</h2>
        <ul>
          {items.filter((i) => !i.type).map((i) => <li key={i.key}><button type="button" className={`btn ${picked === i.key ? 'primary' : ''}`} aria-pressed={picked === i.key}
            onClick={() => { setPicked(i.key); setSplit(0); }}><i className={i.out ? 'out' : ''} />
            <span>{i.label}<small>{t(site.lease.demo ? (i.out ? 'outside_line' : 'inside_line') : i.out ? 'outside_mapped' : 'inside_mapped')}</small></span></button></li>)}
          {TYPES.map((k) => {
            const all = items.filter((i) => i.type === k);
            const next = all[(all.findIndex((i) => i.key === picked) + 1) % Math.max(all.length, 1)];
            return all.length > 0 && <li key={k}><button type="button" className={`btn ${pick?.type === k ? 'primary' : ''}`} onClick={() => { setPicked(next.key); setSplit(0); }}>
              <i className={k} /><Truck aria-hidden />{t(`ba_${k}`)} <b>{all.length}</b></button></li>;
          })}
        </ul>
        <button type="button" className="btn" disabled={!pick} onClick={() => { setPicked(null); setSplit(start); }}><ZoomOut aria-hidden />{t('ba_whole')}</button>
        <small className="ba-credit">{site.source}</small>
      </aside>
    </div>
  </section>;
}
