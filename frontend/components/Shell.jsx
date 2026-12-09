import Head from 'next/head';
import Link from 'next/link';
import { useRouter } from 'next/router';
import { useEffect, useState } from 'react';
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

function EngineState({ health }) {
  const s = health.status;
  const cls = s === 'ready' ? 'ready' : s === 'loading' || s === 'connecting' ? 'loading' : 'error';
  const n = health.members?.length || 0;
  const text = {
    ready: `Engine ready, ${n} model${n === 1 ? '' : 's'}`,
    loading: 'Loading models…',
    connecting: 'Connecting…',
    offline: 'Backend offline',
    error: 'Engine error',
  }[s] || s;
  return (
    <span className={`engine ${cls}`} role="status" title={health.error || API_BASE}>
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
        <title>{title ? `${title}, NeuroScan AI` : 'NeuroScan AI'}</title>
        <meta name="description" content="Research workstation for multi-label chest radiograph analysis with explainability and uncertainty." />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <link rel="icon" type="image/svg+xml" href="/favicon.svg" />
      </Head>
      <header className="topbar">
        <Link href="/" className="brand" aria-label="NeuroScan AI, workstation">
          <span className="wordmark">NeuroScan <em>AI</em></span>
          <span className="brand-sub">Chest radiograph intelligence, v2 research</span>
        </Link>
        <nav className="nav" aria-label="Primary">
          <Link href="/" aria-current={router.pathname === '/' ? 'page' : undefined}>Workstation</Link>
          <Link href="/model" aria-current={router.pathname === '/model' ? 'page' : undefined}>Model card & evaluation</Link>
        </nav>
        <div className="grow" />
        <EngineState health={health} />
      </header>
      <div className="disclaimer">
        <strong>Research prototype, not a medical device.</strong> Not cleared or validated for clinical use. Outputs are
        model estimates that must be reviewed by a qualified radiologist.
      </div>
      {typeof children === 'function' ? children(health) : children}
    </div>
  );
}
