import { useEffect, useRef } from 'react';
import { Bell, ChevronDown, Inbox, LayoutGrid, Moon, Search, Sun } from 'lucide-react';
import { useI18n, type Lang } from '../i18n';

export type Role = 'officer' | 'collector' | 'squad';
export type AppView = 'iccc' | 'terrain' | 'operations' | 'audit' | 'change' | 'recon' | 'halts' | 'cases' | 'twin' | 'environment' | 'system';
export const DISTRICTS = ['Chandrapur', 'Gadchiroli', 'Nagpur'] as const;
const VIEW_LABEL = { operations: 'nav_alerts_map', terrain: 'nav_measure_volume', system: 'nav_system', audit: 'nav_lease_audit', change: 'nav_change_review', recon: 'nav_reconciliation', iccc: 'nav_iccc', halts: 'nav_halts', cases: 'nav_cases', twin: 'nav_twin', environment: 'nav_environment' } as const;

export function TopBar({ role, onRole, view, theme, onTheme, search, onSearch, district, onDistrict, guided, onGuided }: {
  role: Role; onRole: (r: Role) => void; view: AppView; guided: boolean; onGuided: (g: boolean) => void;
  theme: 'light' | 'dark'; onTheme: () => void; search: string; onSearch: (q: string) => void;
  district: string; onDistrict: (d: string) => void;
}) {
  const { t, lang, setLang } = useI18n();
  const searchRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const focusSearch = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        searchRef.current?.focus();
      }
      if (event.key === 'Escape' && document.activeElement === searchRef.current) {
        searchRef.current?.blur();
      }
    };
    window.addEventListener('keydown', focusSearch);
    return () => window.removeEventListener('keydown', focusSearch);
  }, []);
  return (
    <header className="command-bar">
      <div className="command-context">
        <span className="context-crumb">{t('maharashtra')}</span><ChevronDown size={14} aria-hidden="true" />
        <span className="context-divider" />
        <strong>{guided ? t('nav_flow') : t(VIEW_LABEL[view])}</strong>
      </div>
      <label className="global-search">
        <Search size={16} aria-hidden="true" />
        <input ref={searchRef} type="search" value={search} onChange={(event) => onSearch(event.target.value)}
          placeholder={t('search_placeholder')} aria-label={t('search_placeholder')} />
        <kbd>Ctrl K</kbd>
      </label>
      <div className="command-actions">
        <button type="button" className="mode-toggle" aria-pressed={!guided} onClick={() => onGuided(!guided)}
          title={guided ? t('all_tools') : t('guided_mode')}>
          {guided ? <LayoutGrid size={15} /> : <Inbox size={15} />}<span>{guided ? t('all_tools') : t('guided_mode')}</span>
        </button>
        <label className="role-preview district-select"><span>{t('district_select')}</span>
          <select value={district} onChange={(e) => onDistrict(e.target.value)} aria-label={t('district_select')}>
            <option value="">{t('all_districts')}</option>
            {DISTRICTS.map((d) => <option key={d} value={d}>{d}</option>)}
            {guided && <option value="Showcase">{t('district_showcase')}</option>}
          </select>
        </label>
        <label className="role-preview"><span>{t('role_preview')}</span>
          <select value={role} onChange={(e) => onRole(e.target.value as Role)} aria-label={t('role_preview')}>
            <option value="officer">{t('role_officer')}</option>
            <option value="collector">{t('role_collector')}</option>
            <option value="squad">{t('role_squad')}</option>
          </select>
        </label>
        <div className="lang-toggle" role="group" aria-label={t('language')}>
          {(['en', 'mr'] as Lang[]).map((l) => <button key={l} className={lang === l ? 'active' : ''}
            aria-pressed={lang === l} onClick={() => setLang(l)}>{l === 'en' ? 'EN' : 'मराठी'}</button>)}
        </div>
        <button className="icon-action" type="button" disabled title={t('notifications_unavailable')} aria-label={t('notifications_unavailable')}>
          <Bell size={17} />
        </button>
        <button className="icon-action theme-action" type="button" onClick={onTheme}
          aria-label={theme === 'light' ? t('switch_dark') : t('switch_light')} title={theme === 'light' ? t('switch_dark') : t('switch_light')}>
          {theme === 'light' ? <Moon size={17} /> : <Sun size={17} />}
        </button>
        <div className="user-avatar" aria-label={t('demo_officer')}>MO</div>
      </div>
    </header>
  );
}
