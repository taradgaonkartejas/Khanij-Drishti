import { useState } from 'react'
import { NAV } from '../lib/links'
import { scrollToSection } from '../lib/scroll'
import { Dialog } from '../ui/Dialog'
import { Logo } from '../ui/Logo'

type Notice = 'contact' | 'privacy'

const NOTICES: Record<Notice, { title: string; body: string[] }> = {
  contact: {
    title: 'Contact',
    body: ['Contact details have not been published yet. KhanijDrishti is currently a prototype, and this space is reserved for the team responsible for its deployment.'],
  },
  privacy: {
    title: 'Privacy Policy',
    body: [
      'This page has no forms, sets no cookies and loads no analytics or third-party scripts.',
      'A full privacy policy for the KhanijDrishti platform will be published here before any live deployment.',
    ],
  },
}

export function Footer() {
  const [notice, setNotice] = useState<Notice | null>(null)
  // Keep the last text on screen while the dialog animates out.
  const [shown, setShown] = useState<Notice>('contact')
  const show = (id: Notice) => {
    setShown(id)
    setNotice(id)
  }
  const link = 'flex min-h-11 cursor-pointer items-center text-[#cbd7e4] transition-colors hover:text-teal'
  return (
    <footer className="border-t border-white/10 bg-ink">
      <div className="shell flex flex-col gap-8 py-12 lg:flex-row lg:items-start lg:justify-between lg:py-16">
        <div>
          <Logo />
          <p className="mt-4 max-w-md text-sm leading-relaxed text-muted">
            KhanijDrishti supports investigation. It does not decide whether mining is illegal; an authorised officer reviews every finding. Figures and scenes on this page are illustrative.
          </p>
        </div>
        <nav aria-label="Footer" className="grid grid-cols-2 gap-x-8 xs:grid-cols-3 lg:flex lg:gap-8">
          {NAV.map(({ id, label }) => <a key={id} href={`#${id}`} onClick={(event) => { event.preventDefault(); scrollToSection(id) }} className={link}>{label}</a>)}
          <button type="button" onClick={() => show('contact')} className={link}>Contact</button>
          <button type="button" onClick={() => show('privacy')} className={link}>Privacy Policy</button>
        </nav>
      </div>
      <div className="shell border-t border-white/10 py-6 text-sm text-muted">
        <p>© {new Date().getFullYear()} KhanijDrishti. All rights reserved.</p>
        <p className="mt-1 text-xs">Earth imagery: NASA Visible Earth.</p>
      </div>
      <Dialog open={notice !== null} title={NOTICES[shown].title} onClose={() => setNotice(null)}>
        {NOTICES[shown].body.map((text) => <p key={text}>{text}</p>)}
      </Dialog>
    </footer>
  )
}
