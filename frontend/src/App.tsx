import { lazy, Suspense, useEffect, useState } from 'react';
import { Activity, Box, FolderOpen, Leaf, Gavel, GitCompareArrows, MonitorDot, Scale, LayoutDashboard, ListOrdered, Mountain, PanelLeftClose, PanelLeftOpen, Server, ShieldCheck } from 'lucide-react';
import { TopBar, type AppView, type Role } from './components/TopBar';
import { WorkflowStepper } from './components/WorkflowStepper';
import { useI18n } from './i18n';

const TerrainWorkbench = lazy(() => import('./components/TerrainWorkbench').then((m) => ({ default: m.TerrainWorkbench })));
const AlertsMap = lazy(() => import('./components/AlertsMap'));
const SystemPage = lazy(() => import('./components/SystemPage'));
const LeaseAudit = lazy(() => import('./components/LeaseAudit'));
const ChangeReview = lazy(() => import('./components/ChangeReview'));
const Reconciliation = lazy(() => import('./components/Reconciliation'));
const CommandCentre = lazy(() => import('./components/CommandCentre'));
const HaltQueue = lazy(() => import('./components/HaltQueue'));
const Cases = lazy(() => import('./components/Cases'));
const LeaseTwin = lazy(() => import('./components/LeaseTwin'));
const Environment = lazy(() => import('./components/Environment'));
const AlertFlow = lazy(() => import('./components/AlertFlow'));
const OFFICER = 'DMO (demo officer)';
type Theme = 'light' | 'dark';

export default function App() {
  const { t } = useI18n();
  const [role, setRole] = useState<Role>('officer');
  const [view, setView] = useState<AppView>('iccc');
  const [search, setSearch] = useState('');
  const [district, setDistrict] = useState(() => localStorage.getItem('kd-district') ?? '');
  const [leaseId, setLeaseId] = useState<string | null>(null);
  const [caseId, setCaseId] = useState<string | null>(null);
  const [theme, setTheme] = useState<Theme>(() => localStorage.getItem('kd-theme') === 'dark' ? 'dark' : 'light');
  const [guided, setGuided] = useState(() => localStorage.getItem('kd-guided') !== 'false');
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => localStorage.getItem('kd-sidebar-collapsed-v3') !== 'false');

  useEffect(() => {
    localStorage.setItem('kd-theme', theme);
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  useEffect(() => { localStorage.setItem('kd-district', district); }, [district]);
  useEffect(() => { localStorage.setItem('kd-guided', String(guided)); }, [guided]);
  // The before/after showcase sites live only in the guided inboxes.
  useEffect(() => { if (!guided && district === 'Showcase') setDistrict(''); }, [guided, district]);
  useEffect(() => { localStorage.setItem('kd-sidebar-collapsed-v3', String(sidebarCollapsed)); }, [sidebarCollapsed]);

  return (
    <div className={`app-shell ${sidebarCollapsed ? 'sidebar-collapsed' : ''} ${guided ? 'guided' : ''}`} data-theme={theme}>
      <a className="skip-link" href="#main-content">Skip to workspace</a>
      <aside className="app-sidebar" aria-label="Application navigation">
        <div className="sidebar-brand-row">
          <a className="sidebar-brand" href="#main-content" aria-label="KhanijDrishti home">
            <span className="brand-symbol"><Mountain size={21} strokeWidth={2.4} /></span>
            <span className="sidebar-brand-copy"><strong>{t('app_title')}</strong><small>{t('app_subtitle')}</small></span>
          </a>
          <button className="sidebar-collapse-toggle" type="button" aria-label={sidebarCollapsed ? t('expand_sidebar') : t('collapse_sidebar')}
            aria-expanded={!sidebarCollapsed} title={sidebarCollapsed ? t('expand_sidebar') : t('collapse_sidebar')}
            onClick={() => setSidebarCollapsed((collapsed) => !collapsed)}>
            {sidebarCollapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
          </button>
        </div>
        <div className="jurisdiction-card">
          <span className="jurisdiction-icon"><ShieldCheck size={16} /></span>
          <span><small>{t('jurisdiction')}</small><strong>{t('maharashtra')}</strong></span>
        </div>
        <div className="sidebar-section-label">{t('nav_group_monitor')}</div>
        <nav className="side-nav" aria-label={t('nav_group_monitor')}>
          <button type="button" className={view === 'iccc' ? 'active' : ''} aria-label={t('nav_iccc')} title={t('nav_iccc')} aria-current={view === 'iccc' ? 'page' : undefined} onClick={() => setView('iccc')}>
            <MonitorDot size={18} /><span>{t('nav_iccc')}</span>
          </button>
          <button type="button" className={view === 'operations' ? 'active' : ''} aria-label={t('nav_alerts_map')} title={t('nav_alerts_map')} aria-current={view === 'operations' ? 'page' : undefined} onClick={() => setView('operations')}>
            <LayoutDashboard size={18} /><span>{t('nav_alerts_map')}</span>
          </button>
        </nav>
        <div className="sidebar-section-label">{t('nav_group_investigate')}</div>
        <nav className="side-nav" aria-label={t('nav_group_investigate')}>
          <button type="button" className={view === 'audit' ? 'active' : ''} aria-label={t('nav_lease_audit')} title={t('nav_lease_audit')} aria-current={view === 'audit' ? 'page' : undefined} onClick={() => setView('audit')}>
            <ListOrdered size={18} /><span>{t('nav_lease_audit')}</span>
          </button>
          <button type="button" className={view === 'change' ? 'active' : ''} aria-label={t('nav_change_review')} title={t('nav_change_review')} aria-current={view === 'change' ? 'page' : undefined} onClick={() => setView('change')}>
            <GitCompareArrows size={18} /><span>{t('nav_change_review')}</span>
          </button>
          <button type="button" className={view === 'terrain' ? 'active' : ''} aria-label={t('nav_measure_volume')} title={t('nav_measure_volume')} aria-current={view === 'terrain' ? 'page' : undefined} onClick={() => setView('terrain')}>
            <Mountain size={18} /><span>{t('nav_measure_volume')}</span>
          </button>
          <button type="button" className={view === 'twin' ? 'active' : ''} aria-label={t('nav_twin')} title={t('nav_twin')} aria-current={view === 'twin' ? 'page' : undefined} onClick={() => setView('twin')}>
            <Box size={18} /><span>{t('nav_twin')}</span>
          </button>
          <button type="button" className={view === 'environment' ? 'active' : ''} aria-label={t('nav_environment')} title={t('nav_environment')} aria-current={view === 'environment' ? 'page' : undefined} onClick={() => setView('environment')}>
            <Leaf size={18} /><span>{t('nav_environment')}</span>
          </button>
        </nav>
        <div className="sidebar-section-label">{t('nav_group_act')}</div>
        <nav className="side-nav" aria-label={t('nav_group_act')}>
          <button type="button" className={view === 'recon' ? 'active' : ''} aria-label={t('nav_reconciliation')} title={t('nav_reconciliation')} aria-current={view === 'recon' ? 'page' : undefined} onClick={() => setView('recon')}>
            <Scale size={18} /><span>{t('nav_reconciliation')}</span>
          </button>
          <button type="button" className={view === 'halts' ? 'active' : ''} aria-label={t('nav_halts')} title={t('nav_halts')} aria-current={view === 'halts' ? 'page' : undefined} onClick={() => setView('halts')}>
            <Gavel size={18} /><span>{t('nav_halts')}</span>
          </button>
          <button type="button" className={view === 'cases' ? 'active' : ''} aria-label={t('nav_cases')} title={t('nav_cases')} aria-current={view === 'cases' ? 'page' : undefined} onClick={() => setView('cases')}>
            <FolderOpen size={18} /><span>{t('nav_cases')}</span>
          </button>
          <button type="button" className={view === 'system' ? 'active' : ''} aria-label={t('nav_system')} title={t('nav_system')} aria-current={view === 'system' ? 'page' : undefined} onClick={() => setView('system')}>
            <Server size={18} /><span>{t('nav_system')}</span>
          </button>
        </nav>
        <div className="sidebar-bottom">
          <div className="environment-chip"><span className="environment-dot" /><span>{t('sample_environment')}</span></div>
          <div className="sidebar-help"><span className="help-icon"><Activity size={16} /></span><span><strong>{t('decision_support')}</strong><small>{t('officer_review_required')}</small></span></div>
        </div>
      </aside>
      <div className="app-main">
        <TopBar role={role} onRole={setRole} view={view} theme={theme}
          onTheme={() => setTheme((current) => current === 'light' ? 'dark' : 'light')}
          search={search} onSearch={setSearch} district={district} onDistrict={setDistrict} guided={guided} onGuided={setGuided} />
        <div className={`app-content ${!guided && view === 'terrain' ? 'terrain-content' : 'screen-content'}`} id="main-content" tabIndex={-1}>
          {!guided && <WorkflowStepper view={view} />}
          <Suspense fallback={<div className="terrain-loading">{t('loading_workspace')}</div>}>
            {guided && <AlertFlow role={role} district={district} theme={theme} officer={OFFICER} />}
            {!guided && <>
            {view === 'terrain' && <TerrainWorkbench theme={theme} leaseId={leaseId} officer={OFFICER} onLease={setLeaseId} onOpen={setView} />}
            {view === 'operations' && <AlertsMap district={district} theme={theme} officer={OFFICER} onLease={setLeaseId} onOpen={setView} />}
            {view === 'audit' && <LeaseAudit district={district} officer={OFFICER} selected={leaseId} onSelect={setLeaseId}
              onReviewChange={(id) => { setLeaseId(id); setView('change'); }} />}
            {view === 'iccc' && <CommandCentre district={district} onLease={setLeaseId}
              onOpen={(v, id) => { if (id) setLeaseId(id); setView(v); }} />}
            {view === 'twin' && <LeaseTwin district={district} leaseId={leaseId} onLease={setLeaseId} theme={theme} onOpen={setView} />}
            {view === 'environment' && <Environment district={district} officer={OFFICER} leaseId={leaseId} onLease={setLeaseId} />}
            {view === 'halts' && <HaltQueue district={district} officer={OFFICER} onOpenCase={(id) => { setCaseId(id); setView('cases'); }} />}
            {view === 'system' && <SystemPage />}
            {view === 'cases' && <Cases district={district} officer={OFFICER} caseId={caseId} onCase={setCaseId} />}
            {view === 'recon' && <Reconciliation district={district} leaseId={leaseId} onLease={setLeaseId} />}
            {view === 'change' && <ChangeReview district={district} officer={OFFICER} leaseId={leaseId} onLease={setLeaseId} theme={theme} />}
            </>}
          </Suspense>
        </div>
      </div>
    </div>
  );
}
