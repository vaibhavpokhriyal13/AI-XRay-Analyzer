import Head from 'next/head';
import Link from 'next/link';
import { useRouter } from 'next/router';
import { useEffect, useState } from 'react';
import { Activity } from 'lucide-react';
import { api, API_BASE } from '@/lib/api';

export function useHealth() {
  const [health, setHealth] = useState({ status: 'connecting' });
  useEffect(() => {
    let alive = true;
    let timer;
    const poll = async () => {
      try {
        const h = await api.health();
        if (alive) setHealth(h);
        if (h.status !== 'ready') timer = setTimeout(poll, 3000);
      } catch (e) {
        if (alive) setHealth({ status: 'offline', error: e.message });
        timer = setTimeout(poll, 5000);
      }
    };
    poll();
    return () => { alive = false; clearTimeout(timer); };
  }, []);
  return health;
}

function HealthPill({ health }) {
  const s = health.status;
  const cls = s === 'ready' ? 'ready' : s === 'loading' || s === 'connecting' ? 'loading' : 'error';
  const text = {
    ready: `Engine ready · ${health.members?.length || 0} models`,
    loading: 'Loading models…',
    connecting: 'Connecting…',
    offline: 'Backend offline',
    error: 'Engine error',
  }[s] || s;
  return (
    <span className={`pill ${cls}`} title={health.error || API_BASE}>
      <span className="dot" />
      {text}
    </span>
  );
}

export default function Shell({ title, children }) {
  const router = useRouter();
  const health = useHealth();
  return (
    <div className="shell">
      <Head>
        <title>{title ? `${title} · NeuroScan AI` : 'NeuroScan AI'}</title>
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <link rel="icon" type="image/svg+xml" href="/favicon.svg" />
      </Head>
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark"><Activity size={17} /></span>
          NeuroScan AI
          <span className="dim small" style={{ fontWeight: 500 }}>Chest Radiograph Intelligence · v2 research</span>
        </div>
        <nav className="nav">
          <Link href="/" className={router.pathname === '/' ? 'active' : ''}>Workstation</Link>
          <Link href="/model" className={router.pathname === '/model' ? 'active' : ''}>Model card & evaluation</Link>
        </nav>
        <div className="grow" />
        <HealthPill health={health} />
      </header>
      <div className="disclaimer">
        <strong>Research prototype — not a medical device.</strong> Not cleared or validated for clinical use. Outputs are
        model estimates that must be reviewed by a qualified radiologist.
      </div>
      {typeof children === 'function' ? children(health) : children}
    </div>
  );
}
