import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, Camera, Check, ClipboardCheck, ExternalLink, FileText, Inbox, Undo2, Info, MapPin, Send, ShieldAlert, XCircle } from 'lucide-react';
import type { FeatureCollection, MultiPolygon, Polygon } from 'geojson';
import { alertApi, beforeAfterApi, caseApi, leaseApi, reportUrl, type BeforeAfterSite, type CandidateProps, type LeaseAlert, type LeaseAlertSummary, type AlertSummaryLine, type LeaseDetail, type LeaseRisk, type OfficerStep } from '../api';
import { GeoCanvas, GeoPath, ScaleBar, boundsOf } from './GeoCanvas';
import { FieldReportBar, PhotoStrip } from './flowShared';
import { SquadCamera, liveCameraAvailable, type Fix } from './SquadCamera';
import { useI18n } from '../i18n';
import type { Role } from './TopBar';
import { FlagChip, LeaseTag, RiskBadge, ha } from './leaseShared';

const ChangeReview = lazy(() => import('./ChangeReview'));
const LeaseAudit = lazy(() => import('./LeaseAudit'));
const Lease3D = lazy(() => import('./Lease3D'));
const GroundPanel = lazy(() => import('./GroundPanel'));
const CollectorCase = lazy(() => import('./CollectorFlow'));
const TerrainWorkbench = lazy(() => import('./TerrainWorkbench').then((m) => ({ default: m.TerrainWorkbench })));
const Reconciliation = lazy(() => import('./Reconciliation'));
const Environment = lazy(() => import('./Environment'));

type Key = Parameters<ReturnType<typeof useI18n>['t']>[0];
// Volume is switched off for now (Tejas, 24 Dec): add 'volume' back after 'ground' to bring the step back.
const STEPS: OfficerStep[] = ['alert', 'boundary', 'ground', /* 'volume', */ 'records', 'environment', 'decide'];
const isShowcase = (a: { boundary_quality: string | null }) => a.boundary_quality === 'showcase';
/** The answers an officer can record on each step (the decide step has its own actions). */
const ANSWERS: Record<Exclude<OfficerStep, 'decide'>, string[]> = {
  alert: ['real_change', 'seasonal', 'not_sure'],
  boundary: ['outline_ok', 'outline_wrong'],
  ground: ['ground_dug', 'ground_no_change', 'not_sure'],
  volume: ['volume_accepted', 'needs_survey'],
  records: ['records_noted'],
  environment: ['env_checked'],
};
type CollectorTab = 'awaiting' | 'closed' | 'orders';
const ROLE_STAGE = { officer: 'officer_review', squad: 'field_check', collector: 'awaiting_collector' } as const;
const noop = () => {};
const scanned = new Set<string>();

/** Landing page for every role: their inbox, or one alert's guided steps. */
export default function AlertFlow({ role, district, theme, officer }: {
  role: Role; district: string; theme: 'light' | 'dark'; officer: string;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  useEffect(() => { setOpen(null); }, [role, district]);
  const exit = (msg: string | null) => { setOpen(null); setNotice(msg); };
  if (open && role === 'officer') {
    return <OfficerCase alertId={open} district={district} theme={theme} officer={officer} onExit={exit} />;
  }
  if (open && role === 'squad') return <SquadVisit alertId={open} onExit={exit} />;
  if (open && role === 'collector') return <Suspense fallback={<div className="pane-empty">…</div>}>
    <CollectorCase alertId={open} theme={theme} onExit={exit} /></Suspense>;
  return <RoleInbox role={role} district={district} notice={notice} onOpen={(id) => { setNotice(null); setOpen(id); }} />;
}

// ------------------------------------------------------------------ inbox
const inrCr = (v: number) => `₹${(v / 1e7).toLocaleString('en-IN', { maximumFractionDigits: 1 })} cr`;
/** What the card asks the user to do, per the plan: Review, Visit site, Approve order. */
function cardAction(role: Role, tab: CollectorTab): Key {
  if (role === 'officer') return 'card_review';
  if (role === 'squad') return 'card_visit';
  return tab === 'closed' ? 'card_check_closure' : tab === 'orders' ? 'card_view_order' : 'card_approve_order';
}
function RoleInbox({ role, district, notice, onOpen }: {
  role: Role; district: string; notice: string | null; onOpen: (id: string) => void;
}) {
  const { t } = useI18n();
  const [items, setItems] = useState<LeaseAlertSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<CollectorTab>('awaiting');
  const [counts, setCounts] = useState<Record<CollectorTab, number> | null>(null);
  const [summary, setSummary] = useState<AlertSummaryLine | null>(null);
  useEffect(() => {
    if (role !== 'collector') return;
    let live = true;
    setSummary(null);
    alertApi.summary(district || undefined).then((r) => { if (live) setSummary(r); }).catch(() => {});
    return () => { live = false; };
  }, [role, district, notice]);
  useEffect(() => {
    let live = true;
    setItems(null); setError(null);
    const key = district || '*';
    const d = district || undefined;
    const load = role !== 'collector' ? alertApi.list(ROLE_STAGE[role], d)
      : tab === 'closed' ? alertApi.list('closed', d, 'no_issue') : alertApi.list(tab === 'orders' ? 'order_issued' : 'awaiting_collector', d);
    (scanned.has(key) ? Promise.resolve() : alertApi.scan(d).then(() => { scanned.add(key); }))
      .catch(() => { /* scan is best effort; the list still loads */ })
      .then(() => load)
      .then((r) => { if (live) setItems(r); })
      .catch((e: Error) => { if (live) setError(e.message); });
    if (role === 'collector') {
      Promise.all([alertApi.list('awaiting_collector', d), alertApi.list('closed', d, 'no_issue'), alertApi.list('order_issued', d)])
        .then(([a, c, o]) => { if (live) setCounts({ awaiting: a.length, closed: c.filter((x) => !x.collector_reviewed).length, orders: o.length }); })
        .catch(() => {});
    }
    return () => { live = false; };
  }, [role, district, tab]);
  const guided = true;
  return <section className="screen-page guided-inbox">
    <header className="screen-heading">
      <div>
        <div className="eyebrow">{t(`role_${role}` as Key)} · {district || t('all_districts')}</div>
        <h1>{t((role === 'collector' && tab !== 'awaiting' ? `ctitle_${tab}` : `inbox_title_${role}`) as Key)}</h1>
        <p>{t((role === 'collector' && tab !== 'awaiting' ? `chint_${tab}` : `inbox_hint_${role}`) as Key)}</p>
      </div>
    </header>
    {notice && <div className="flow-notice" role="status"><Check size={16} />{notice}</div>}
    {role === 'collector' && summary && <p className="district-summary" role="status">
      <span><b>{summary.open_alerts}</b> {t('sum_open_alerts')}</span>
      <span><b>{inrCr(summary.royalty_at_risk_inr)}</b> ± {inrCr(summary.royalty_at_risk_unc_inr_1sigma)} {t('sum_royalty')}
        {summary.placeholder_rate ? <small> ({t('placeholder_rate')})</small> : null}</span>
      <span><b>{summary.halts_approved_this_month}</b> {t('sum_halts_month')}</span>
    </p>}
    {role === 'collector' && <div className="collector-bar">
      <div className="seg" role="tablist" aria-label={t('inbox_title_collector')}>
        {(['awaiting', 'closed', 'orders'] as CollectorTab[]).map((k) => <button key={k} type="button" role="tab" aria-selected={tab === k}
          className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{t(`ctab_${k}` as Key)}{counts ? ` (${counts[k]})` : ''}</button>)}
      </div>
      <a className="btn" href={reportUrl(district || undefined)} target="_blank" rel="noreferrer"><FileText size={14} />{t('exec_report_pdf')}</a>
    </div>}
    {error && <div className="error" role="alert"><Info size={16} />{t('api_error')} <small>({error})</small></div>}
    {!guided && <div className="sample-notice" role="note"><Info size={17} aria-hidden="true" /><span>{t('inbox_next_phase')}</span></div>}
    {!items && !error && <div className="pane-empty">{t('loading')}</div>}
    {items && items.length === 0 && <div className="inbox-empty"><Inbox size={22} /><strong>{t('inbox_empty')}</strong></div>}
    {items && items.length > 0 && <ol className="inbox-list">
      {items.map((a) => <li key={a.alert_id}>
        <button type="button" className="inbox-card" onClick={() => onOpen(a.alert_id)} disabled={!guided}>
          <span className="inbox-card-main">
            <span className="inbox-card-title"><strong>{a.lease_id}</strong><LeaseTag simulated={a.simulated} quality={a.boundary_quality} /></span>
            <span className="muted">{a.lessee ?? '–'} · {a.mineral ?? '–'} · {a.district ?? '–'}</span>
            <span className="inbox-card-flags">
              {a.reason.flags.map((f) => <FlagChip key={f} flag={f} />)}
              {a.reason.halt_basis?.includes('over_quota') && <FlagChip flag="over_quota" />}
              {a.has_field_report && <span className="flag-chip info"><ClipboardCheck size={13} />{t('field_report_in')}</span>}
            </span>
            {a.field_request && role === 'squad' && <span className="inbox-card-request">{a.field_request}</span>}
            {a.returned_note && role === 'officer' && <span className="inbox-card-request returned">
              <Undo2 size={13} />{t('returned_by_collector')}: {a.returned_note.note}</span>}
            {a.closed_note && <span className="inbox-card-request">{t('officer_closed_because')}: {a.closed_note}
              {a.collector_reviewed ? ` · ${t('closure_confirmed')}` : ''}</span>}
          </span>
          <span className="inbox-card-side">
            <span className="inbox-metric"><b>{ha(a.reason.outside_change_m2)} ha</b><small>{t('outside_lease')}</small></span>
            {a.reason.risk_score != null && <RiskBadge score={a.reason.risk_score} level={a.reason.risk_level ?? 'low'} />}
            {guided && <span className="btn primary">{t(cardAction(role, tab))}<ArrowRight size={14} /></span>}
          </span>
        </button>
      </li>)}
    </ol>}
  </section>;
}

// ------------------------------------------------------------------ officer guided case
function OfficerCase({ alertId, district, theme, officer, onExit }: {
  alertId: string; district: string; theme: 'light' | 'dark'; officer: string; onExit: (msg: string | null) => void;
}) {
  const { t } = useI18n();
  const [alert, setAlert] = useState<LeaseAlert | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [step, setStep] = useState<OfficerStep>('alert');
  const [boundaryView, setBoundaryView] = useState<'map' | '3d'>('3d');
  const [answer, setAnswer] = useState<string | null>(null);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    // Opening the alert opens its case and hashed evidence file (simulated leases), so nothing is lost if the
    // officer stops halfway.
    alertApi.get(alertId)
      .then((a) => a.stage === 'officer_review' && a.simulated && !a.case_id
        ? alertApi.act(alertId, { action: 'start', actor: officer }).catch(() => a) : a)
      .then(setAlert).catch((e: Error) => setError(e.message));
  }, [alertId, officer]);
  // Real leases have no dispatch or EC records connected: those steps are skipped, with the reason shown.
  // Showcase sites (before/after pack, SIMULATED) have only the ground-type evidence; the Ground type step shows
  // only where a before/after site exists for the lease.
  const skipped = useMemo(() => new Set<OfficerStep>(alert && !alert.simulated ? ['records', 'environment'] : []), [alert]);
  // A lease with a before/after pair (hyperspectral / LISS-IV) opens on the Hyperspectral check, whichever check
  // raised the alert; the Sentinel-2 change map follows as the second look.
  const steps = useMemo(() => {
    if (!alert) return STEPS;
    if (isShowcase(alert)) return ['ground', 'decide'] as OfficerStep[];
    const list = STEPS.filter((s) => !skipped.has(s) && (s !== 'ground' || alert.has_before_after));
    return alert.has_before_after ? ['ground' as OfficerStep, ...list.filter((s) => s !== 'ground')] : list;
  }, [alert, skipped]);
  useEffect(() => { if (alert && !steps.includes(step)) setStep(steps[0]); }, [alert, steps, step]);
  const idx = steps.indexOf(step);
  useEffect(() => {
    const saved = alert?.steps?.[step];
    setAnswer(saved?.answer ?? null);
    setNote(saved?.note ?? '');
  }, [step, alert]);

  // Only a failed load replaces the page; a refused action (missing note, wrong stage) shows above the step.
  if (error && !alert) return <section className="screen-page"><div className="error" role="alert"><Info size={16} />{t('api_error')} <small>({error})</small></div></section>;
  if (!alert) return <section className="screen-page"><div className="pane-empty">{t('loading')}</div></section>;
  const lease = alert.lease_id;
  const scope = alert.district ?? district;

  const go = async (to: number) => {
    setError(null);
    if (step !== 'decide' && (answer || note.trim())) {
      setBusy(true);
      try {
        setAlert(await alertApi.act(alertId, { action: 'save_step', actor: officer, note: note.trim() || undefined,
          data: { step, answer } }));
      } catch (e) { setError((e as Error).message); setBusy(false); return; }
      setBusy(false);
    }
    setStep(steps[Math.max(0, Math.min(steps.length - 1, to))]);
  };

  return <section className="screen-page guided-case">
    <header className="guided-head">
      <button type="button" className="btn ghost" onClick={() => onExit(null)}><ArrowLeft size={14} />{t('back_to_inbox')}</button>
      <div className="guided-title">
        <strong>{lease}</strong><LeaseTag simulated={alert.simulated} quality={alert.boundary_quality} />
        <span className="muted">{alert.lessee ?? '–'} · {alert.mineral ?? '–'} · {alert.alert_id}
          {alert.case_id ? ` · ${alert.case_id}` : ''}</span>
        <a className="btn ghost sm" href={reportUrl(scope || undefined)} target="_blank" rel="noreferrer"><FileText size={13} />{t('exec_report_pdf')}</a>
      </div>
      <ol className="guided-steps" aria-label={t('guided_steps')}>
        {steps.map((s, i) => <li key={s} className={s === step ? 'on' : alert.steps?.[s] ? 'done' : ''}>
          <button type="button" onClick={() => go(i)} aria-current={s === step ? 'step' : undefined}>
            <span className="guided-step-n">{alert.steps?.[s] && s !== step ? <Check size={12} /> : i + 1}</span>
            {t(`step_${s}` as Key)}
          </button>
        </li>)}
      </ol>
    </header>
    {error && <div className="error" role="alert"><Info size={16} />{error}</div>}
    {alert.returned_note && <div className="returned-bar" role="note"><Undo2 size={16} />
      <strong>{t(alert.returned_note.from === 'collector_reopen' ? 'reopened_by_collector' : 'returned_by_collector')}:</strong>
      <span>“{alert.returned_note.note}” · {alert.returned_note.by}</span></div>}
    {alert.field_report && <FieldReportBar alert={alert} />}
    {skipped.size > 0 && step === 'boundary' && <div className="sample-notice" role="note"><Info size={17} /><span>{t('steps_skipped_real')}</span></div>}
    <div className={`guided-body ${step === 'volume' ? 'terrain-content' : ''}`}>
      <Suspense fallback={<div className="pane-empty">{t('loading_workspace')}</div>}>
        {step === 'alert' && <ChangeReview district={scope} officer={officer} leaseId={lease} onLease={noop} theme={theme} />}
        {step === 'boundary' && <>
          <div className="seg boundary-view" role="group" aria-label={t('view_mode')}>
            <button type="button" className={boundaryView === 'map' ? 'on' : ''} aria-pressed={boundaryView === 'map'} onClick={() => setBoundaryView('map')}>{t('view_map')}</button>
            <button type="button" className={boundaryView === '3d' ? 'on' : ''} aria-pressed={boundaryView === '3d'} onClick={() => setBoundaryView('3d')}>{t('view_3d')}</button>
          </div>
          {boundaryView === '3d' ? <Lease3D leaseId={lease} />
            : <LeaseAudit district={scope} officer={officer} selected={lease} onSelect={noop} onReviewChange={noop} />}
        </>}
        {step === 'ground' && <GroundPanel leaseId={lease} theme={theme} />}
        {step === 'volume' && <TerrainWorkbench theme={theme} leaseId={lease} officer={officer} onLease={noop} onOpen={noop} />}
        {step === 'records' && <Reconciliation district={scope} leaseId={lease} onLease={noop} />}
        {step === 'environment' && <Environment district={scope} officer={officer} leaseId={lease} onLease={noop} />}
        {step === 'decide' && <DecidePanel alert={alert} steps={steps} officer={officer} onDone={onExit} onError={setError} />}
      </Suspense>
    </div>
    {step !== 'decide' && <footer className="guided-foot">
      <div className="guided-question">
        <span className="eyebrow">{t('step')} {idx + 1} / {steps.length}</span>
        <strong>{t(`q_${step}` as Key)}</strong>
      </div>
      <div className="seg" role="radiogroup" aria-label={t(`q_${step}` as Key)}>
        {ANSWERS[step].map((a) => <button key={a} type="button" role="radio" aria-checked={answer === a}
          className={answer === a ? 'on' : ''} onClick={() => setAnswer(answer === a ? null : a)}>{t(`ans_${a}` as Key)}</button>)}
      </div>
      <input className="guided-note" value={note} onChange={(e) => setNote(e.target.value)} placeholder={t('note_optional')}
        aria-label={t('note_optional')} />
      <div className="guided-nav">
        <button type="button" className="btn" disabled={idx === 0 || busy} onClick={() => go(idx - 1)}><ArrowLeft size={14} />{t('back')}</button>
        <button type="button" className="btn primary" disabled={busy} onClick={() => go(idx + 1)}>{t('next')}<ArrowRight size={14} /></button>
      </div>
    </footer>}
  </section>;
}

// ------------------------------------------------------------------ flying squad: three steps per site visit
const SQUAD_STEPS = ['site', 'check', 'submit'] as const;
type SquadStep = typeof SQUAD_STEPS[number];
const CHECKS = ['digging_seen', 'machines_present', 'vehicles_loading', 'pillars_found'] as const;
// Extra check when the alert has hyperspectral / LISS-IV dug patches: the squad confirms it walked them.
const DUG_CHECK = 'dug_patches_visited';
const SQUAD = 'Flying squad';

function currentPosition(): Promise<{ lat: number; lon: number } | null> {
  if (!('geolocation' in navigator)) return Promise.resolve(null);
  return new Promise((done) => navigator.geolocation.getCurrentPosition(
    (p) => done({ lat: p.coords.latitude, lon: p.coords.longitude }), () => done(null), { timeout: 6000, maximumAge: 60000 }));
}

function SquadVisit({ alertId, onExit }: { alertId: string; onExit: (msg: string | null) => void }) {
  const { t } = useI18n();
  const [alert, setAlert] = useState<LeaseAlert | null>(null);
  const [geo, setGeo] = useState<{ detail: LeaseDetail; cands: FeatureCollection<Polygon | MultiPolygon, CandidateProps> | null } | null>(null);
  const [step, setStep] = useState<SquadStep>('site');
  const [checks, setChecks] = useState<Record<string, boolean>>({});
  const [illegal, setIllegal] = useState<boolean | null>(null);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const [camera, setCamera] = useState(false);
  const [site, setSite] = useState<BeforeAfterSite | null>(null);

  useEffect(() => { alertApi.get(alertId).then(setAlert).catch((e: Error) => setError(e.message)); }, [alertId]);
  useEffect(() => {
    setSite(null);
    if (alert?.has_before_after) beforeAfterApi.forLease(alert.lease_id).then(setSite).catch(() => setSite(null));
  }, [alert?.lease_id, alert?.has_before_after]);
  // Dug patches from the Hyperspectral check, largest outside the lease first: each is a place to visit.
  const patches = useMemo(() => [...(site?.digging ?? [])]
    .sort((a, b) => b.outside_ha - a.outside_ha || b.area_ha - a.area_ha)
    .map((d, i) => {
      const bb = boundsOf([d.geometry], 0);
      return bb ? { id: `D${i + 1}`, d, lat: (bb[1] + bb[3]) / 2, lon: (bb[0] + bb[2]) / 2 } : null;
    }).filter((p): p is NonNullable<typeof p> => !!p), [site]);
  const checkList = useMemo(() => patches.length ? [DUG_CHECK, ...CHECKS] : [...CHECKS], [patches.length]);
  useEffect(() => {
    if (!alert) return;
    Promise.all([leaseApi.lease(alert.lease_id), leaseApi.candidates(alert.lease_id).catch(() => null)])
      .then(([detail, cands]) => setGeo({ detail, cands })).catch(() => setGeo(null));
  }, [alert?.lease_id]);
  const bounds = useMemo(() => geo ? boundsOf([geo.detail.audit_buffer.geometry, geo.detail.lease.geometry], 0.12) : null, [geo]);
  // Where to go: the largest change patch outside the lease, else the middle of the lease.
  const target = useMemo(() => {
    if (!geo || !bounds) return null;
    if (patches.length) return { lat: patches[0].lat, lon: patches[0].lon, what: patches[0].id };
    const outside = (geo.cands?.features ?? []).filter((f) => f.properties.location === 'outside')
      .sort((a, b) => b.properties.area_m2 - a.properties.area_m2)[0];
    const bb = outside ? boundsOf([outside.geometry], 0) : boundsOf([geo.detail.lease.geometry], 0);
    if (!bb) return null;
    return { lat: (bb[1] + bb[3]) / 2, lon: (bb[0] + bb[2]) / 2, what: outside ? outside.properties.candidate_id : null };
  }, [geo, bounds, patches]);

  if (error && !alert) return <section className="screen-page"><div className="error" role="alert"><Info size={16} />{t('api_error')} <small>({error})</small></div></section>;
  if (!alert) return <section className="screen-page"><div className="pane-empty">{t('loading')}</div></section>;
  const idx = SQUAD_STEPS.indexOf(step);

  const addPhotos = async (files: FileList | null) => {
    if (!files?.length) return;
    setBusy(true); setError(null);
    const pos = await currentPosition();
    try {
      for (const f of Array.from(files)) await alertApi.addPhoto(alertId, f, SQUAD, pos);
      setAlert(await alertApi.get(alertId));
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
    if (file.current) file.current.value = '';
  };
  // Live camera: each photo is uploaded as soon as it is kept, with the GPS fix from the moment of capture.
  const addLivePhoto = async (f: File, fix: Fix | null) => {
    setBusy(true); setError(null);
    try {
      await alertApi.addPhoto(alertId, f, SQUAD, fix ? { lat: fix.lat, lon: fix.lon } : null);
      setAlert(await alertApi.get(alertId));
      setBusy(false);
      return true;
    } catch (e) { setError((e as Error).message); setBusy(false); return false; }
  };
  const live = liveCameraAvailable();
  const submit = async () => {
    setError(null);
    if (illegal === null) { setError(t('squad_need_answer')); setStep('check'); return; }
    setBusy(true);
    try {
      await alertApi.act(alertId, { action: 'submit_field', actor: SQUAD, note: note.trim() || undefined,
        data: { ...checks, illegal_activity_seen: illegal } });
      onExit(`${alert.lease_id}: ${t('done_field')}`);
    } catch (e) { setError((e as Error).message); setBusy(false); }
  };

  if (camera) return <SquadCamera leaseId={alert.lease_id} busy={busy} onPhoto={addLivePhoto} uploadError={error}
    onClose={() => setCamera(false)} />;
  return <section className="screen-page guided-case squad-visit">
    <header className="guided-head">
      <button type="button" className="btn ghost" onClick={() => onExit(null)}><ArrowLeft size={14} />{t('back_to_inbox')}</button>
      <div className="guided-title">
        <strong>{alert.lease_id}</strong><LeaseTag simulated={alert.simulated} quality={alert.boundary_quality} />
        <span className="muted">{alert.lessee ?? '–'} · {alert.mineral ?? '–'}</span>
      </div>
      <ol className="guided-steps" aria-label={t('guided_steps')}>
        {SQUAD_STEPS.map((s, i) => <li key={s} className={s === step ? 'on' : i < idx ? 'done' : ''}>
          <button type="button" onClick={() => setStep(s)} aria-current={s === step ? 'step' : undefined}>
            <span className="guided-step-n">{i < idx ? <Check size={12} /> : i + 1}</span>{t(`squad_step_${s}` as Key)}</button>
        </li>)}
      </ol>
    </header>
    {alert.field_request && <div className="field-request" role="note"><strong>{t('officer_asks')}:</strong> {alert.field_request}</div>}
    {error && <div className="error" role="alert"><Info size={16} />{error}</div>}
    <div className="squad-body">
      {step === 'site' && <div className="squad-site">
        <div className="pane squad-map">
          {bounds && geo ? <GeoCanvas bounds={bounds} label={`${t('lease_map')} ${alert.lease_id}`}>
            <rect className="geo-bg" x={0} y={0} width={1000} height={5000} />
            <GeoPath geometry={geo.detail.audit_buffer.geometry} className="geo-ring" title={t('audit_ring')} />
            <GeoPath geometry={geo.detail.lease.geometry} className="geo-lease" title={alert.lease_id} />
            {geo.cands?.features.map((f) => <GeoPath key={f.properties.candidate_id} geometry={f.geometry}
              className={`geo-cand ${f.properties.location}`} title={`${f.properties.candidate_id} · ${ha(f.properties.area_m2)} ha`} />)}
            {patches.map((p) => <GeoPath key={p.id} geometry={p.d.geometry} className={`geo-dug ${p.d.outside_ha > 0 ? 'outside' : 'inside'}`}
              title={`${p.id} · ${p.d.area_ha.toFixed(1)} ha`} />)}
            <ScaleBar bounds={bounds} />
          </GeoCanvas> : <div className="pane-empty">{t('loading')}</div>}
          <div className="geo-legend"><span><i className="lg-lease" />{t('lease_boundary')}</span>
            <span><i className="lg-ring" />{t('audit_ring')}</span><span><i className="lg-out" />{t('change_outside')}</span>
            {patches.length > 0 && <span><i className="lg-dug" />{t('squad_dug_legend')}</span>}</div>
        </div>
        <div className="pane squad-goto">
          <h2><MapPin size={18} />{t('squad_go_to')}</h2>
          {target ? <>
            <p className="squad-coords">{target.lat.toFixed(5)}° N, {target.lon.toFixed(5)}° E</p>
            <p className="muted">{patches.length ? `${t('squad_dug_first')} ${target.what}` : target.what ? `${t('squad_patch')} ${target.what}` : t('squad_lease_centre')}</p>
            <a className="btn primary" href={`https://www.google.com/maps/search/?api=1&query=${target.lat.toFixed(6)},${target.lon.toFixed(6)}`}
              target="_blank" rel="noreferrer"><ExternalLink size={14} />{t('open_in_maps')}</a>
          </> : <p className="muted">{t('loading')}</p>}
          {patches.length > 0 && <div className="squad-dug">
            <h3>{t('squad_dug_title')}</h3>
            <p className="muted small">{t('squad_dug_hint')}{site?.after.date ? ` (${site.before.date ?? '–'} → ${site.after.date})` : ''}</p>
            <ol className="squad-dug-list">
              {patches.slice(0, 8).map((p) => <li key={p.id}>
                <span className="squad-dug-id">{p.id}</span>
                <span><b>{p.d.area_ha.toFixed(1)} ha</b> <small className={p.d.outside_ha > 0 ? 'out' : 'in'}>
                  {p.d.outside_ha > 0 ? `${p.d.outside_ha.toFixed(1)} ha ${t('outside_lease').toLowerCase()}` : t('inside_lease')}</small></span>
                <a className="btn sm" href={`https://www.google.com/maps/search/?api=1&query=${p.lat.toFixed(6)},${p.lon.toFixed(6)}`}
                  target="_blank" rel="noreferrer" aria-label={`${t('open_in_maps')} ${p.id}`}><ExternalLink size={13} /></a>
              </li>)}
            </ol>
          </div>}
          <p className="muted small">{t('squad_safety')}</p>
        </div>
      </div>}
      {step === 'check' && <div className="pane squad-check">
        <h2>{t('squad_step_check')}</h2>
        <div className="squad-checks">
          {checkList.map((c) => <label key={c} className={`squad-toggle ${checks[c] ? 'on' : ''}`}>
            <input type="checkbox" checked={!!checks[c]} onChange={(e) => setChecks({ ...checks, [c]: e.target.checked })} />
            <span>{t(`check_${c}` as Key)}</span></label>)}
        </div>
        <fieldset className="squad-illegal"><legend>{t('squad_illegal_q')}</legend>
          <div className="seg" role="radiogroup">
            <button type="button" role="radio" aria-checked={illegal === true} className={illegal === true ? 'on' : ''} onClick={() => setIllegal(true)}>{t('yes')}</button>
            <button type="button" role="radio" aria-checked={illegal === false} className={illegal === false ? 'on' : ''} onClick={() => setIllegal(false)}>{t('no')}</button>
          </div></fieldset>
        <label className="decide-note"><span>{t('squad_note')}</span>
          <textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder={t('squad_note_hint')} /></label>
        <div className="squad-photos">
          <input ref={file} type="file" accept="image/jpeg,image/png" capture="environment" multiple hidden
            onChange={(e) => addPhotos(e.target.files)} />
          <button type="button" className="btn primary squad-camera-btn" disabled={busy}
            onClick={() => live ? setCamera(true) : file.current?.click()}><Camera size={18} />{t('take_photo')}</button>
          <span className="muted small">{live ? t('photo_hint_live') : t('photo_hint_fallback')}</span>
          {alert.field_photos.length > 0 && <PhotoStrip alertId={alert.alert_id} photos={alert.field_photos} />}
        </div>
      </div>}
      {step === 'submit' && <div className="pane squad-check">
        <h2>{t('squad_step_submit')}</h2>
        <ul className="decide-answers">
          {checkList.map((c) => <li key={c}><span>{t(`check_${c}` as Key)}</span><b>{checks[c] ? t('yes') : t('no')}</b></li>)}
          <li><span>{t('squad_illegal_q')}</span><b>{illegal === null ? '–' : illegal ? t('yes') : t('no')}</b></li>
          <li><span>{t('squad_note')}</span><b>{note.trim() || '–'}</b></li>
          <li><span>{t('photos')}</span><b>{alert.field_photos.length}</b></li>
        </ul>
        <p className="muted">{t('squad_submit_hint')}</p>
        <button type="button" className="btn primary squad-submit" disabled={busy} onClick={submit}><Send size={15} />{t('submit_report')}</button>
      </div>}
    </div>
    <footer className="guided-foot squad-foot">
      <div className="guided-question"><span className="eyebrow">{t('step')} {idx + 1} / {SQUAD_STEPS.length}</span>
        <strong>{t(`squad_step_${step}` as Key)}</strong></div>
      <div className="guided-nav">
        <button type="button" className="btn" disabled={idx === 0} onClick={() => setStep(SQUAD_STEPS[idx - 1])}><ArrowLeft size={14} />{t('back')}</button>
        {idx < SQUAD_STEPS.length - 1 && <button type="button" className="btn primary" onClick={() => setStep(SQUAD_STEPS[idx + 1])}>{t('next')}<ArrowRight size={14} /></button>}
      </div>
    </footer>
  </section>;
}

function DecidePanel({ alert, steps, officer, onDone, onError }: {
  steps: OfficerStep[];
  alert: LeaseAlert; officer: string; onDone: (msg: string) => void; onError: (e: string | null) => void;
}) {
  const { t } = useI18n();
  const [risk, setRisk] = useState<LeaseRisk | null>(null);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (alert.simulated && !isShowcase(alert)) caseApi.leaseRisk(alert.lease_id).then(setRisk).catch(() => setRisk(null));
  }, [alert]);
  const act = async (action: 'close' | 'send_to_squad' | 'recommend_halt', done: Key) => {
    onError(null);
    if (!note.trim()) { onError(t('note_required')); return; }
    setBusy(true);
    try { await alertApi.act(alert.alert_id, { action, actor: officer, note: note.trim() }); onDone(`${alert.lease_id}: ${t(done)}`); }
    catch (e) { onError((e as Error).message); setBusy(false); }
  };
  return <div className="decide-page">
    <section className="pane decide-summary" aria-label={t('decide_summary')}>
      <div className="pane-head"><h2>{t('decide_summary')}</h2></div>
      <div className="metric-grid">
        <div className="metric"><span>{t('outside_lease')}</span><b>{ha(alert.reason.outside_change_m2)} ha</b></div>
        <div className="metric"><span>{t('inside_lease')}</span><b>{ha(alert.reason.inside_change_m2)} ha</b></div>
        {risk && <div className="metric"><span>{t('risk_score')}</span><b><RiskBadge score={risk.score} level={risk.level} /></b></div>}
      </div>
      {risk && risk.factors.length > 0 && <ul className="decide-factors">
        {risk.factors.filter((f) => f.points > 0).map((f) => <li key={f.factor}><b>+{f.points}</b> {f.detail}</li>)}
      </ul>}
      <h3>{t('decide_answers')}</h3>
      <ul className="decide-answers">
        {steps.filter((s) => s !== 'decide').map((s) => {
          const a = alert.steps?.[s];
          return <li key={s}><span>{t(`step_${s}` as Key)}</span>
            <b>{a?.answer ? t(`ans_${a.answer}` as Key) : '–'}</b>{a?.note && <small>{a.note}</small>}</li>;
        })}
      </ul>
      {alert.field_request && <p className="muted">{t('field_request_sent')}: “{alert.field_request}”</p>}
    </section>
    <section className="pane decide-actions" aria-label={t('step_decide')}>
      <div className="pane-head"><h2>{t('q_decide')}</h2></div>
      <label className="decide-note"><span>{t('decide_note')}</span>
        <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} placeholder={t('decide_note_hint')} /></label>
      <button type="button" className="decide-option" disabled={busy} onClick={() => act('close', 'done_closed')}>
        <XCircle size={18} /><span><b>{t('act_close')}</b><small>{t('act_close_hint')}</small></span></button>
      <button type="button" className="decide-option" disabled={busy} onClick={() => act('send_to_squad', 'done_squad')}>
        <Send size={18} /><span><b>{t('act_squad')}</b><small>{t('act_squad_hint')}</small></span></button>
      <button type="button" className="decide-option primary" disabled={busy || !alert.simulated || isShowcase(alert)} onClick={() => act('recommend_halt', 'done_halt')}>
        <ShieldAlert size={18} /><span><b>{t('act_halt')}</b><small>{isShowcase(alert) ? t('act_halt_showcase') : alert.simulated ? t('act_halt_hint') : t('act_halt_real')}</small></span></button>
    </section>
  </div>;
}
