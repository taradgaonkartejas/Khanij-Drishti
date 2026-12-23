import { useState } from 'react';
import { AlertTriangle, CheckCircle2 } from 'lucide-react';
import { beforeAfterApi, type BeforeAfterSite, type HyperPictures } from '../api';
import { useI18n } from '../i18n';
import { GeoCanvas, GeoImage, GeoPath, ScaleBar } from './GeoCanvas';
import { Tag, isOutside } from './SitePictures';

type Pic = 'natural' | 'infrared' | 'ground';

/** 2D hyperspectral panel: one picture, the lease line and what the AI detected. */
export default function HyperPanel({ site }: { site: BeforeAfterSite & { hyper: HyperPictures } }) {
  const { t } = useI18n();
  const [pic, setPic] = useState<Pic>('infrared');
  const [when, setWhen] = useState<'before' | 'after'>('after');
  const [marks, setMarks] = useState(true);
  const H = site.hyper;
  const out = site.digging.filter(isOutside).length;
  return <section className="before-after" aria-label={t('hs_title')}>
    <p className={`ba-answer ${site.digging.length ? 'suspected' : ''}`}>{site.digging.length ? <AlertTriangle aria-hidden /> : <CheckCircle2 aria-hidden />}
      <span>{t(!site.digging.length ? 'ba_none' : out ? 'ba_answer_mine' : 'ba_answer_inside')}</span></p>
    <div className="ba-layout">
      <div className="ba-main">
        <div className="hs-tools">
          <div className="seg" role="group" aria-label={t('hs_picture')}>
            {(['natural', 'infrared', 'ground'] as const).map((k) => <button key={k} type="button" className={pic === k ? 'on' : ''} aria-pressed={pic === k} onClick={() => setPic(k)}>{t(`hs_pic_${k}`)}</button>)}
          </div>
          <div className="seg" role="group" aria-label={t('hs_when')}>
            {(['before', 'after'] as const).map((k) => <button key={k} type="button" className={when === k ? 'on' : ''} aria-pressed={when === k} onClick={() => setWhen(k)}>{t(k)}</button>)}
          </div>
        </div>
        <div className="pane ba-stage still">
          <GeoCanvas bounds={site.bounds} label={`${site.name}: ${t('hs_title')}`}>
            <GeoImage href={beforeAfterApi.photo(pic === 'natural' ? site[when].photo : H[pic][when])} bounds={site.bounds} />
            <GeoPath geometry={site.lease.geometry} className="ba-lease under" />
            <GeoPath geometry={site.lease.geometry} className="ba-lease" title={t('lease_boundary')} />
            <Tag geometry={site.lease.geometry} text={t('lease_line')} below />
            {marks && when === 'after' && site.digging.map((d, i) => <g key={i}>
              <GeoPath geometry={d.geometry} className="ba-mark digging under" />
              <GeoPath geometry={d.geometry} className={`ba-mark digging ${isOutside(d) ? 'out' : ''}`} />
              <Tag geometry={d.geometry} text={`${t('ba_digging')} ${i + 1}`} /></g>)}
            <ScaleBar bounds={site.bounds} />
          </GeoCanvas>
        </div>
      </div>
      <aside className="pane ba-list">
        <label className="ba-check"><input type="checkbox" checked={marks} onChange={(e) => setMarks(e.target.checked)} />{t('ba_show_marks')}</label>
        <p className="ba-key"><i className="lease" />{t('lease_line')}</p>
        <h2>{t('hs_detected')}</h2>
        {!site.digging.length && <p>{t('ba_none')}</p>}
        {site.digging.map((d, i) => <p key={i} className="ba-key"><i className={isOutside(d) ? 'out' : ''} />
          <span>{t('ba_digging')} {i + 1}<small>{t(isOutside(d) ? 'outside_line' : 'inside_line')}</small></span></p>)}
        {pic === 'ground' ? <><h2>{t('hs_colours')}</h2>
          {H.kinds.map((k, i) => <p key={k} className="ba-key"><i className="fill" style={{ background: H.colours[i] }} />{t(`hs_kind_${k}` as never)}</p>)}</>
          : <p className="hs-hint">{t(`hs_hint_${pic}`)}</p>}
        <small className="ba-credit">{site.source}</small>
      </aside>
    </div>
  </section>;
}
