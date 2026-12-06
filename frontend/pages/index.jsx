import { useCallback, useEffect, useState } from 'react';
import Shell from '@/components/Shell';
import Worklist from '@/components/Worklist';
import Viewer from '@/components/Viewer';
import Findings from '@/components/Findings';
import Report from '@/components/Report';
import Quality from '@/components/Quality';
import Review from '@/components/Review';
import { api } from '@/lib/api';

const TABS = [
  ['findings', 'Findings'],
  ['report', 'Report'],
  ['quality', 'Quality & anatomy'],
  ['review', 'Review'],
];

function Workstation({ health }) {
  const ready = health.status === 'ready';
  const [studies, setStudies] = useState([]);
  const [result, setResult] = useState(null);
  const [selected, setSelected] = useState(null);
  const [tab, setTab] = useState('findings');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [pending, setPending] = useState(null); // rejected upload awaiting optional force

  const refresh = useCallback(() => api.studies().then(setStudies).catch(() => {}), []);
  useEffect(() => { if (ready) refresh(); }, [ready, refresh]);

  const show = (r) => {
    setResult(r);
    const first = r.findings?.find((f) => f.status !== 'negative') || r.findings?.[0];
    setSelected(first?.label || null);
    setTab(r.status === 'rejected' ? 'quality' : 'findings');
  };

  const upload = async (file, reference, force = false) => {
    setBusy(true);
    setError(null);
    try {
      const r = await api.analyze(file, { reference, force });
      show(r);
      setPending(r.status === 'rejected' ? { file, reference } : null);
      refresh();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const open = async (id) => {
    setError(null);
    setPending(null);
    try { show(await api.study(id)); } catch (e) { setError(e.message); }
  };

  const remove = async (id) => {
    await api.deleteStudy(id).catch((e) => setError(e.message));
    if (result?.study_id === id) setResult(null);
    refresh();
  };

  return (
    <div className="ws">
      <aside className="col no-print">
        <Worklist studies={studies} activeId={result?.study_id} onSelect={open} onDelete={remove} onUpload={upload}
          busy={busy} ready={ready} />
      </aside>

      <section className="col no-print" style={{ overflow: 'hidden' }}>
        <Viewer result={result} selected={selected} />
      </section>

      <aside className="col">
        {!ready && (
          <div className="section">
            <div className={`callout ${health.status === 'offline' || health.status === 'error' ? 'err' : 'warn'} small`}>
              {health.status === 'offline'
                ? <>Inference service unreachable. Start it with <code className="mono">npm run backend</code> from the repository root.</>
                : health.status === 'error' ? `Engine failed to load: ${health.error}` : 'Loading models — first start downloads ~250 MB of pretrained weights.'}
            </div>
          </div>
        )}
        {error && <div className="section"><div className="callout err small">{error}</div></div>}
        {!result && ready && (
          <div className="section stack small muted">
            <b style={{ color: 'var(--text)' }}>How it works</b>
            <span>1. Quality gate and chest-anatomy check reject non-radiographs and unusable images.</span>
            <span>2. An ensemble of DenseNet-121 models (trained at different institutions) scores {health.members?.length ? 'every finding' : 'each finding'}, with test-time augmentation; their spread is the uncertainty.</span>
            <span>3. Grad-CAM++ heatmaps are mapped onto segmented lung zones and the heart; the cardiothoracic ratio is measured.</span>
            <span>4. A deterministic report is rendered where every sentence links to its evidence.</span>
          </div>
        )}
        {result && (
          <>
            <div className="tabs">
              {TABS.map(([k, label]) => (
                <button key={k} className={`tab ${tab === k ? 'active' : ''}`} onClick={() => setTab(k)}>{label}</button>
              ))}
            </div>
            {result.status === 'rejected' && (
              <div className="section stack">
                <div className="callout err small">{result.message}</div>
                {pending && (
                  <button className="btn sm" onClick={() => upload(pending.file, pending.reference, true)} disabled={busy}>
                    Analyse anyway (research override — results unreliable)
                  </button>
                )}
              </div>
            )}
            {tab === 'findings' && result.status !== 'rejected' && <Findings result={result} selected={selected} onSelect={setSelected} />}
            {tab === 'report' && <Report result={result} onSelect={(l) => { setSelected(l); }} />}
            {tab === 'quality' && <Quality result={result} />}
            {tab === 'review' && result.status !== 'rejected' && <Review result={result} onSaved={() => open(result.study_id)} />}
          </>
        )}
      </aside>
    </div>
  );
}

export default function Home() {
  return <Shell title="Workstation">{(health) => <Workstation health={health} />}</Shell>;
}
