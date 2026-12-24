import { ClipboardCheck } from 'lucide-react';
import { alertApi, type FieldPhoto, type LeaseAlert } from '../api';
import { useI18n } from '../i18n';

export function FieldReportBar({ alert }: { alert: LeaseAlert }) {
  const { t } = useI18n();
  const r = alert.field_report!;
  return <div className={`field-report-bar ${r.illegal_activity_seen ? 'critical' : 'ok'}`} role="note">
    <ClipboardCheck size={16} />
    <strong>{t('field_report')}:</strong>
    <span>{r.illegal_activity_seen ? t('field_illegal_yes') : t('field_illegal_no')}</span>
    {r.note && <span className="muted">“{r.note}” · {r.by}</span>}
    {alert.field_photos.length > 0 && <PhotoStrip alertId={alert.alert_id} photos={alert.field_photos} small />}
  </div>;
}

export function PhotoStrip({ alertId, photos, small }: { alertId: string; photos: FieldPhoto[]; small?: boolean }) {
  return <span className={`photo-strip ${small ? 'small' : ''}`}>
    {photos.map((p) => <a key={p.photo_id} href={alertApi.photoUrl(alertId, p.photo_id)} target="_blank" rel="noreferrer"
      title={`${p.taken_by} · ${p.lat != null ? `${p.lat.toFixed(5)}, ${p.lon!.toFixed(5)}` : 'no GPS'} · SHA-256 ${p.sha256.slice(0, 12)}…`}>
      <img src={alertApi.photoUrl(alertId, p.photo_id)} alt={p.filename || p.photo_id} loading="lazy" /></a>)}
  </span>;
}
