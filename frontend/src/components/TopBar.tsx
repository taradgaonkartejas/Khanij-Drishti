import { Bell, Moon, Mountain, Sun } from 'lucide-react';
import { useI18n, type Lang } from '../i18n';

export type Role = 'officer' | 'collector' | 'squad';
export type AppView = 'iccc' | 'terrain' | 'operations' | 'audit' | 'change' | 'recon' | 'halts' | 'cases' | 'twin' | 'environment' | 'system';
export const DISTRICTS = ['Chandrapur', 'Gadchiroli', 'Nagpur', 'Bhandara', 'Jalgaon', 'Dhanbad', 'Udaipur'] as const;

export function TopBar({ role, onRole, theme, onTheme, district, onDistrict }: {
  role: Role; onRole: (r: Role) => void; theme: 'light' | 'dark'; onTheme: () => void; district: string; onDistrict: (d: string) => void;
}) {
  const { t, lang, setLang } = useI18n();
  return (
    <header className="command-bar">
      <div className="command-context">
        <span className="brand-symbol"><Mountain size={19} strokeWidth={2.4} aria-hidden="true" /></span>
        <strong>{t('app_title')}</strong>
      </div>
      <div className="command-actions">
        <label className="role-preview district-select"><span>{t('district_select')}</span>
          <select value={district} onChange={(e) => onDistrict(e.target.value)} aria-label={t('district_select')}>
            <option value="">{t('all_districts')}</option>
            {DISTRICTS.map((d) => <option key={d} value={d}>{d}</option>)}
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
