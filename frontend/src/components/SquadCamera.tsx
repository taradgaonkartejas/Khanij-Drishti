import { useCallback, useEffect, useRef, useState } from 'react';
import { Camera, Check, Crosshair, RefreshCw, RotateCcw, SwitchCamera, X } from 'lucide-react';
import { useI18n } from '../i18n';

export interface Fix { lat: number; lon: number; accuracy: number; at: number }

/** Camera access and GPS both need a secure page (https or localhost). On a phone over plain http on the LAN
 * neither is offered, so the caller falls back to the phone's own camera through a file input. */
export const liveCameraAvailable = () =>
  typeof window !== 'undefined' && window.isSecureContext && !!navigator.mediaDevices?.getUserMedia;

/**
 * Full-screen live camera for the flying squad. The photo is taken in the app, stamped with the lease, the time
 * and the GPS fix at the moment of capture, and handed back as a JPEG. Nothing is picked from the gallery.
 */
export function SquadCamera({ leaseId, onPhoto, onClose, busy, uploadError }: {
  leaseId: string; busy: boolean; onClose: () => void; uploadError?: string | null;
  onPhoto: (file: File, fix: Fix | null) => Promise<boolean>;
}) {
  const { t } = useI18n();
  const video = useRef<HTMLVideoElement>(null);
  const stream = useRef<MediaStream | null>(null);
  const [facing, setFacing] = useState<'environment' | 'user'>('environment');
  const [error, setError] = useState<string | null>(null);
  const [fix, setFix] = useState<Fix | null>(null);
  const [shot, setShot] = useState<{ blob: Blob; url: string; fix: Fix | null } | null>(null);
  const [taken, setTaken] = useState(0);

  // Live GPS while the camera is open, so the stamp uses a fresh position, not one from minutes ago.
  useEffect(() => {
    if (!navigator.geolocation) return;
    const id = navigator.geolocation.watchPosition(
      (p) => setFix({ lat: p.coords.latitude, lon: p.coords.longitude, accuracy: p.coords.accuracy, at: Date.now() }),
      () => setFix(null), { enableHighAccuracy: true, maximumAge: 5000, timeout: 20000 });
    return () => navigator.geolocation.clearWatch(id);
  }, []);

  const stop = () => { stream.current?.getTracks().forEach((tr) => tr.stop()); stream.current = null; };
  useEffect(() => {
    let live = true;
    setError(null);
    navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: facing }, width: { ideal: 1920 }, height: { ideal: 1080 } }, audio: false })
      .then((s) => {
        if (!live) { s.getTracks().forEach((tr) => tr.stop()); return; }
        stop(); stream.current = s;
        if (video.current) { video.current.srcObject = s; video.current.play().catch(() => {}); }
      })
      .catch((e: Error) => { if (live) setError(e.name === 'NotAllowedError' ? t('cam_denied') : `${t('cam_failed')} (${e.message})`); });
    return () => { live = false; stop(); };
  }, [facing]);
  useEffect(() => () => { if (shot) URL.revokeObjectURL(shot.url); }, [shot]);

  const capture = useCallback(() => {
    const v = video.current;
    if (!v || !v.videoWidth) return;
    const c = document.createElement('canvas');
    c.width = v.videoWidth; c.height = v.videoHeight;
    const g = c.getContext('2d')!;
    g.drawImage(v, 0, 0);
    // Burn the record into the picture so it travels with any copy: lease, local time, GPS and its accuracy.
    const now = new Date();
    const lines = [
      `${leaseId} · ${now.toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', hour12: false })} IST`,
      fix ? `${fix.lat.toFixed(6)}° N, ${fix.lon.toFixed(6)}° E  ±${Math.round(fix.accuracy)} m` : t('cam_no_gps'),
    ];
    const fs = Math.max(18, Math.round(c.width / 48));
    g.font = `600 ${fs}px system-ui, sans-serif`;
    const pad = Math.round(fs * 0.6), h = lines.length * fs * 1.35 + pad * 2;
    g.fillStyle = 'rgba(0,0,0,0.62)';
    g.fillRect(0, c.height - h, c.width, h);
    g.fillStyle = '#fff';
    lines.forEach((l, i) => g.fillText(l, pad, c.height - h + pad + fs * (i + 1) * 1.2));
    c.toBlob((b) => { if (b) setShot({ blob: b, url: URL.createObjectURL(b), fix }); }, 'image/jpeg', 0.9);
  }, [fix, leaseId, t]);

  const keep = async () => {
    if (!shot) return;
    const name = `${leaseId}_${new Date().toISOString().replace(/[:.]/g, '-')}.jpg`;
    const ok = await onPhoto(new File([shot.blob], name, { type: 'image/jpeg' }), shot.fix);
    if (ok) { setShot(null); setTaken((n) => n + 1); }
  };

  const gpsState = !fix ? 'none' : fix.accuracy <= 25 ? 'good' : 'weak';
  return <div className="squad-camera" role="dialog" aria-modal="true" aria-label={t('cam_title')}>
    <div className="cam-top">
      <button type="button" className="cam-icon" onClick={() => { stop(); onClose(); }} aria-label={t('cam_done')}><X size={22} /></button>
      <span className={`cam-gps ${gpsState}`}><Crosshair size={14} />
        {fix ? `GPS ±${Math.round(fix.accuracy)} m` : t('cam_gps_wait')}</span>
      <span className="cam-count">{t('photos')}: {taken}</span>
    </div>
    <div className="cam-stage">
      {/* The video stays mounted under the preview, so the live stream is still attached after "Use photo". */}
      {error ? <p className="cam-error" role="alert">{error}</p> : <video ref={video} playsInline muted autoPlay />}
      {shot && <img className="cam-shot" src={shot.url} alt={t('cam_preview')} />}
    </div>
    <div className="cam-bar">
      {shot ? <>
        <button type="button" className="cam-btn" disabled={busy} onClick={() => setShot(null)}><RotateCcw size={20} />{t('cam_retake')}</button>
        <button type="button" className="cam-btn primary" disabled={busy} onClick={keep}>
          {busy ? <RefreshCw size={20} className="spin" /> : <Check size={20} />}{t('cam_use')}</button>
      </> : <>
        <button type="button" className="cam-icon" onClick={() => setFacing(facing === 'environment' ? 'user' : 'environment')}
          aria-label={t('cam_switch')}><SwitchCamera size={22} /></button>
        <button type="button" className="cam-shutter" disabled={!!error} onClick={capture} aria-label={t('cam_capture')}><Camera size={28} /></button>
        <button type="button" className="cam-icon cam-done" onClick={() => { stop(); onClose(); }}>{t('cam_done')}</button>
      </>}
    </div>
    {uploadError && <p className="cam-hint cam-hint-error" role="alert">{uploadError}</p>}
    {!uploadError && gpsState === 'weak' && !shot && <p className="cam-hint">{t('cam_gps_weak')}</p>}
  </div>;
}
