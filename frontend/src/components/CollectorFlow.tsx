import { lazy, Suspense, useEffect, useState } from 'react';
import { ArrowLeft, ArrowRight, Check, CheckCircle2, FileSignature, Info, Pencil, RotateCcw, Save, Undo2, X } from 'lucide-react';
import { alertApi, caseApi, leaseApi, type CaseDetail, type CaseDoc, type LeaseAlert, type LeaseRisk,
  type Reconciliation, type SavedVolumeRun } from '../api';
import { useI18n } from '../i18n';
import { FieldReportBar } from './flowShared';
import { LeaseTag, RiskBadge, ha } from './leaseShared';
import SitePictures, { usePlaceName, useSite } from './SitePictures';

const ChangeReview = lazy(() => import('./ChangeReview'));
const HyperPanel = lazy(() => import('./HyperPanel'));
const noop = () => {};

type Key = Parameters<ReturnType<typeof useI18n>['t']>[0];
type Step = 'evidence' | 'decide' | 'order';
const COLLECTOR = 'District Collector';
const inr = (v: number) => `₹${Math.round(v).toLocaleString('en-IN')}`;

/** The note the officer wrote when they recommended a halt or closed the alert (latest one). */
function officerNote(alert: LeaseAlert): string | null {
  const ev = [...alert.history].reverse().find((h) => h.action === 'halt_recommended' || h.action === 'closed_no_issue');
  return (ev?.detail?.note as string | undefined) ?? alert.closed_note ?? null;
}

/** District Collector: evidence, decision, then the drafted order to sign. Also reviews alerts the officer closed. */
export default function CollectorCase({ alertId, theme, onExit }: {
  alertId: string; theme: 'light' | 'dark'; onExit: (msg: string | null) => void;
}) {
  const { t } = useI18n();
  const place = usePlaceName();
  const [alert, setAlert] = useState<LeaseAlert | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [step, setStep] = useState<Step>('evidence');
  const reload = () => alertApi.get(alertId).then(setAlert).catch((e: Error) => setError(e.message));
  useEffect(() => { reload(); }, [alertId]);

  if (error && !alert) return <section className="screen-page"><div className="error" role="alert"><Info size={16} />{t('api_error')} <small>({error})</small></div></section>;
  if (!alert) return <section className="screen-page"><div className="pane-empty">{t('loading')}</div></section>;
  const steps: Step[] = alert.stage === 'order_issued' ? ['evidence', 'order']
    : alert.stage === 'closed' ? ['evidence', 'decide'] : ['evidence', 'decide', 'order'];
  const idx = steps.indexOf(step);
  const label = (s: Step) => t((s === 'decide' && alert.stage === 'closed' ? 'cstep_review' : `cstep_${s}`) as Key);

  return <section className="screen-page guided-case collector-case">
    <header className="guided-head">
      <button type="button" className="btn ghost" onClick={() => onExit(null)}><ArrowLeft size={14} />{t('back_to_inbox')}</button>
      <div className="guided-title">
        <strong>{place(alert.reason.site, alert.reason.place) || alert.lease_id}</strong><LeaseTag simulated={alert.simulated} quality={alert.boundary_quality} />
        <span className="muted">{alert.reason.site ? alert.lease_id : `${alert.lessee ?? '–'} · ${alert.mineral ?? '–'}`} · {alert.alert_id}
          {alert.case_id ? ` · ${alert.case_id}` : ''}</span>
      </div>
      <ol className="guided-steps" aria-label={t('guided_steps')}>
        {steps.map((s, i) => <li key={s} className={s === step ? 'on' : i < idx ? 'done' : ''}>
          <button type="button" onClick={() => setStep(s)} disabled={s === 'order' && alert.stage !== 'order_issued'}
            aria-current={s === step ? 'step' : undefined}>
            <span className="guided-step-n">{i < idx ? <Check size={12} /> : i + 1}</span>{label(s)}</button>
        </li>)}
      </ol>
    </header>
    {error && <div className="error" role="alert"><Info size={16} />{error}</div>}
    <div className="squad-body">
      {step === 'evidence' && <Evidence alert={alert} theme={theme} />}
      {step === 'decide' && <Decide alert={alert} onError={setError} onExit={onExit}
        onApproved={async () => { await reload(); setStep('order'); }} />}
      {step === 'order' && <OrderStep alert={alert} onError={setError} />}
    </div>
    <footer className="guided-foot">
      <div className="guided-question"><span className="eyebrow">{t('step')} {idx + 1} / {steps.length}</span>
        <strong>{label(step)}</strong></div>
      <div className="guided-nav">
        <button type="button" className="btn" disabled={idx === 0} onClick={() => setStep(steps[idx - 1])}><ArrowLeft size={14} />{t('back')}</button>
        {idx < steps.length - 1 && !(steps[idx + 1] === 'order' && alert.stage !== 'order_issued') &&
          <button type="button" className="btn primary" onClick={() => setStep(steps[idx + 1])}>{t('next')}<ArrowRight size={14} /></button>}
      </div>
    </footer>
  </section>;
}

function Evidence({ alert, theme }: { alert: LeaseAlert; theme: 'light' | 'dark' }) {
  const { t } = useI18n();
  const [risk, setRisk] = useState<LeaseRisk | null>(null);
  const [recon, setRecon] = useState<Reconciliation | null>(null);
  const [vol, setVol] = useState<SavedVolumeRun | null | undefined>(undefined);
  const site = useSite(alert.reason.site);
  const [hyper, setHyper] = useState(false);
  useEffect(() => {
    if (alert.reason.site) return;
    leaseApi.volumeRuns(alert.lease_id).then((r) => setVol(r.runs[0] ?? null)).catch(() => setVol(null));
    if (alert.simulated) {
      caseApi.leaseRisk(alert.lease_id).then(setRisk).catch(() => setRisk(null));
      leaseApi.reconciliation(alert.lease_id).then(setRecon).catch(() => setRecon(null));
    }
  }, [alert.lease_id, alert.simulated, alert.reason.site]);
  const note = officerNote(alert);
  const r = recon?.royalty;
  return <div className="evidence-page">
    <div className="guided-body evidence-imagery">
      <Suspense fallback={<div className="pane-empty">{t('loading_workspace')}</div>}>
        {!alert.reason.site ? <ChangeReview district={alert.district ?? ''} officer="District Collector" leaseId={alert.lease_id} onLease={noop} theme={theme} />
          : !site ? <div className="pane-empty" role="status">{t(site === null ? 'ba_missing' : 'loading')}</div>
            : <div className="evidence-pictures">
              {site.hyper && <div className="seg" role="group" aria-label={t('view_mode')}>
                <button type="button" className={hyper ? '' : 'on'} aria-pressed={!hyper} onClick={() => setHyper(false)}>{t('ba_title')}</button>
                <button type="button" className={hyper ? 'on' : ''} aria-pressed={hyper} onClick={() => setHyper(true)}>{t('hs_title')}</button></div>}
              {hyper && site.hyper ? <HyperPanel site={{ ...site, hyper: site.hyper }} /> : <SitePictures site={site} />}
            </div>}
      </Suspense>
    </div>
    <div className="pane evidence-facts">
      {note && <div className="officer-says"><span className="eyebrow">{t('officer_note')}</span><p>“{note}”</p></div>}
      <div className="metric-grid">
        <div className="metric"><span>{t('outside_lease')}</span><b>{ha(alert.reason.outside_change_m2)} ha</b></div>
        <div className="metric"><span>{t('inside_lease')}</span><b>{ha(alert.reason.inside_change_m2)} ha</b></div>
        {risk && <div className="metric"><span>{t('risk_score')}</span><b><RiskBadge score={risk.score} level={risk.level} /></b></div>}
        {!alert.reason.site && <div className="metric"><span>{t('volume_dug')}</span>
          {vol ? <><b>{Math.round(vol.summary.lease_cut_m3 + vol.summary.ring_cut_m3).toLocaleString('en-IN')} m³</b>
            <small>± {Math.round(Math.hypot(vol.summary.lease_cut_unc_m3, vol.summary.ring_cut_unc_m3)).toLocaleString('en-IN')} m³ ·
              {' '}{vol.summary.before_label} → {vol.summary.after_label}</small></>
            : <b className="muted">{vol === undefined ? '…' : t('volume_not_measured')}</b>}</div>}
        {r && <div className="metric"><span>{t('royalty_at_risk')}</span><b>{inr(r.royalty_at_risk_inr)}</b>
          <small>± {inr(r.royalty_at_risk_unc_inr_1sigma)}{r.placeholder_rate ? ` · ${t('placeholder_rate')}` : ''}</small></div>}
      </div>
      {(risk?.halt_basis ?? alert.reason.halt_basis ?? []).length > 0 && <div className="halt-basis"><span className="eyebrow">{t('halt_basis')}</span>
        <ul>{(risk?.halt_basis ?? alert.reason.halt_basis ?? []).map((b) => <li key={b}>{t(`basis_${b}` as Key)}</li>)}</ul></div>}
      {alert.field_report ? <FieldReportBar alert={alert} /> : <p className="muted">{t('no_field_report')}</p>}
      <details className="evidence-answers"><summary>{t('decide_answers')}</summary>
        <ul className="decide-answers">
          {(alert.reason.site ? (['alert', ...(alert.reason.kind === 'mine' && alert.simulated ? ['spectral'] as const : [])] as const)
            : (['alert', 'boundary', 'volume', 'records', 'environment'] as const)).map((s) => {
            const a = alert.steps?.[s];
            return <li key={s}><span>{t(`step_${s}` as Key)}</span><b>{a?.answer ? t(`ans_${a.answer}` as Key) : '–'}</b>{a?.note && <small>{a.note}</small>}</li>;
          })}
        </ul>
      </details>
      <p className="muted small">{t('evidence_disclaimer')}</p>
    </div>
  </div>;
}

function Decide({ alert, onError, onExit, onApproved }: {
  alert: LeaseAlert; onError: (e: string | null) => void; onExit: (msg: string | null) => void; onApproved: () => void;
}) {
  const { t } = useI18n();
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const closed = alert.stage === 'closed';
  const run = async (action: string, needNote: boolean, done: Key, after: 'exit' | 'approved') => {
    onError(null);
    if (needNote && !note.trim()) { onError(t('note_required')); return; }
    setBusy(true);
    try {
      await alertApi.act(alert.alert_id, { action, actor: COLLECTOR, note: note.trim() || undefined });
      if (after === 'approved') onApproved(); else onExit(`${alert.lease_id}: ${t(done)}`);
    } catch (e) { onError((e as Error).message); }
    setBusy(false);
  };
  return <div className="pane decide-actions collector-decide">
    <div className="pane-head"><h2>{t(closed ? 'cq_review' : 'cq_decide')}</h2></div>
    <label className="decide-note"><span>{t('decide_note')}</span>
      <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} placeholder={t('decide_note_hint')} /></label>
    {closed ? <>
      <button type="button" className="decide-option" disabled={busy || alert.collector_reviewed} onClick={() => run('confirm_closed', false, 'done_confirmed', 'exit')}>
        <CheckCircle2 size={18} /><span><b>{t('act_confirm_closed')}</b><small>{alert.collector_reviewed ? t('closure_confirmed') : t('act_confirm_closed_hint')}</small></span></button>
      <button type="button" className="decide-option" disabled={busy} onClick={() => run('reopen', true, 'done_reopened', 'exit')}>
        <RotateCcw size={18} /><span><b>{t('act_reopen')}</b><small>{t('act_reopen_hint')}</small></span></button>
    </> : <>
      <button type="button" className="decide-option primary" disabled={busy} onClick={() => run('approve', false, 'done_approved', 'approved')}>
        <FileSignature size={18} /><span><b>{t('act_approve')}</b><small>{t('act_approve_hint')}</small></span></button>
      <button type="button" className="decide-option" disabled={busy} onClick={() => run('return', true, 'done_returned', 'exit')}>
        <Undo2 size={18} /><span><b>{t('act_return')}</b><small>{t('act_return_hint')}</small></span></button>
    </>}
  </div>;
}

function OrderStep({ alert, onError }: { alert: LeaseAlert; onError: (e: string | null) => void }) {
  const { t } = useI18n();
  const [kase, setKase] = useState<CaseDetail | null>(null);
  const [texts, setTexts] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const load = () => alert.case_id && caseApi.case(alert.case_id).then(setKase).catch((e: Error) => onError(e.message));
  useEffect(() => { load(); }, [alert.case_id]);
  const docs = (kase?.documents ?? []).filter((d) => d.kind === 'halt_order' && d.status !== 'superseded')
    .sort((a, b) => (a.lang === 'en' ? 0 : 1) - (b.lang === 'en' ? 0 : 1));
  useEffect(() => {
    docs.forEach((d) => { if (!texts[d.doc_id]) caseApi.docText(d.url).then((x) => setTexts((m) => ({ ...m, [d.doc_id]: x }))).catch(() => {}); });
  }, [kase]);
  if (!alert.case_id) return <div className="pane-empty">{t('order_after_approval')}</div>;
  if (!kase) return <div className="pane-empty">{t('loading')}</div>;
  const drafts = docs.filter((d) => d.status === 'draft');
  const sign = async () => {
    onError(null); setBusy(true);
    try { for (const d of drafts) await caseApi.approveDoc(kase.case_id, d.doc_id, COLLECTOR); await load(); }
    catch (e) { onError((e as Error).message); }
    setBusy(false);
  };
  return <div className="order-step">
    <div className="order-head">
      <span><strong>{kase.case_id}</strong> · {drafts.length ? t('order_drafts_ready') : t('order_signed')}</span>
      {drafts.length > 0 && <button type="button" className="btn primary" disabled={busy} onClick={sign}><FileSignature size={15} />{t('sign_order')}</button>}
    </div>
    <div className="order-docs">
      {docs.map((d) => <DocCard key={d.doc_id} doc={d} text={texts[d.doc_id]} busy={busy}
        onSave={async (text) => {
          onError(null); setBusy(true);
          try { setKase(await caseApi.editDoc(kase.case_id, d.doc_id, COLLECTOR, text)); }
          catch (e) { onError((e as Error).message); }
          setBusy(false);
        }} />)}
    </div>
    <p className="muted small">{t('order_not_sent')}</p>
  </div>;
}

function DocCard({ doc, text, busy, onSave }: { doc: CaseDoc; text?: string; busy: boolean; onSave: (t: string) => Promise<void> }) {
  const { t } = useI18n();
  const [draft, setDraft] = useState<string | null>(null);
  const editable = doc.status === 'draft';
  return <article className="pane order-doc" lang={doc.lang}>
    <header><b>{doc.lang === 'en' ? 'English' : 'मराठी'}</b>
      <span className={`state-pill ${doc.status}`}>{doc.status === 'approved' ? <CheckCircle2 size={12} /> : null}
        {t(doc.status === 'approved' ? 'order_doc_signed' : 'order_doc_draft')}</span>
      <small className="muted">SHA-256 {doc.sha256.slice(0, 12)}…</small>
      {editable && draft === null && <button type="button" className="btn ghost small" disabled={busy || text === undefined}
        onClick={() => setDraft(text ?? '')}><Pencil size={13} />{t('edit_wording')}</button>}
      {draft !== null && <span className="order-doc-actions">
        <button type="button" className="btn primary small" disabled={busy || !draft.trim()}
          onClick={async () => { await onSave(draft); setDraft(null); }}><Save size={13} />{t('save_wording')}</button>
        <button type="button" className="btn ghost small" disabled={busy} onClick={() => setDraft(null)}><X size={13} />{t('cancel')}</button>
      </span>}
    </header>
    {draft !== null
      ? <textarea className="order-edit" value={draft} onChange={(e) => setDraft(e.target.value)} aria-label={t('edit_wording')} />
      : <pre>{text ?? t('loading')}</pre>}
  </article>;
}
