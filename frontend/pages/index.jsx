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
      <aside className="col no-print" aria-label="New study and worklist">
        <Worklist studies={studies} activeId={result?.study_id} onSelect={open} onDelete={remove} onUpload={upload}
          busy={busy} ready={ready} />
      </aside>

      <section className="col viewer-col no-print" aria-label="Image viewer">
        <Viewer result={result} selected={selected} />
      </section>

      <aside className="col" aria-label="Findings and report">
        {!ready && (
          <div className="section">
            <div className={`callout ${health.status === 'offline' || health.status === 'error' ? 'err' : 'warn'} small`}>
              {health.status === 'offline'
                ? <>Inference service unreachable. Start it with <code className="mono">npm run backend</code> from the repository root.</>
                : health.status === 'error' ? `Engine failed to load: ${health.error}` : 'Loading models. The first start downloads about 250 MB of pretrained weights.'}
            </div>
          </div>
        )}
        {error && <div className="section"><div className="callout err small">{error}</div></div>}
        {!result && ready && (
          <div className="section stack small muted">
            <h2 className="panel-title">How it works</h2>
            <ol className="steps">
              <li>Quality gate and chest-anatomy check reject non-radiographs and unusable images.</li>
              <li>An ensemble of DenseNet-121 models (trained at different institutions) scores {health.members?.length ? 'every finding' : 'each finding'}, with test-time augmentation; their spread is the uncertainty.</li>
              <li>Grad-CAM++ heatmaps are mapped onto segmented lung zones and the heart; the cardiothoracic ratio is measured.</li>
              <li>A deterministic report is rendered where every sentence links to its evidence.</li>
            </ol>
          </div>
        )}
        {result && (
          <>
            <div className="tabs" role="tablist" aria-label="Study panels">
              {TABS.map(([k, label]) => (
                <button key={k} type="button" role="tab" aria-selected={tab === k} className="tab" onClick={() => setTab(k)}>{label}</button>
              ))}
            </div>
            {result.status === 'rejected' && (
              <div className="section stack">
                <div className="callout err small">{result.message}</div>
                {pending && (
                  <div className="row wrap">
                    <button type="button" className="btn sm" onClick={() => upload(pending.file, pending.reference, true)} disabled={busy}>
                      Analyse anyway
                    </button>
                    <span className="note">Research override, results unreliable.</span>
                  </div>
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
