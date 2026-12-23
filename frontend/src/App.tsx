import { lazy, Suspense, useEffect, useState } from 'react';
import { TopBar, type Role } from './components/TopBar';
import { useI18n } from './i18n';

const AlertFlow = lazy(() => import('./components/AlertFlow'));
const OFFICER = 'DMO (demo officer)';
type Theme = 'light' | 'dark';

/** The app is the step-by-step flow: one inbox per role. The earlier tool screens are no longer reachable. */
export default function App() {
  const { t } = useI18n();
  const [role, setRole] = useState<Role>('officer');
  const [district, setDistrict] = useState(() => localStorage.getItem('kd-district') ?? '');
  const [theme, setTheme] = useState<Theme>(() => localStorage.getItem('kd-theme') === 'dark' ? 'dark' : 'light');

  useEffect(() => {
    localStorage.setItem('kd-theme', theme);
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  useEffect(() => { localStorage.setItem('kd-district', district); }, [district]);

  return (
    <div className="app-shell guided" data-theme={theme}>
      <a className="skip-link" href="#main-content">Skip to workspace</a>
      <div className="app-main">
        <TopBar role={role} onRole={setRole} theme={theme} onTheme={() => setTheme((current) => current === 'light' ? 'dark' : 'light')}
          district={district} onDistrict={setDistrict} />
        <div className="app-content screen-content" id="main-content" tabIndex={-1}>
          <Suspense fallback={<div className="terrain-loading">{t('loading_workspace')}</div>}>
            <AlertFlow role={role} district={district} theme={theme} officer={OFFICER} />
          </Suspense>
        </div>
      </div>
    </div>
  );
}
