import { useState } from 'react';
import { Copy, Download, Printer, Sparkles, ShieldCheck, ShieldAlert } from 'lucide-react';
import { TriageChip } from '@/components/Worklist';

function download(name, text, type = 'text/plain') {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([text], { type }));
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
}

function Statement({ s, onSelect }) {
  const [open, setOpen] = useState(false);
  return (
    <div className={`stmt ${s.status}`} onClick={() => { setOpen(!open); if (s.label) onSelect(s.label); }} style={{ cursor: 'pointer' }}
      title="Click to show the evidence behind this sentence">
      {s.text}
      {open && <div className="evidence">{JSON.stringify(s.evidence, null, 1)}</div>}
    </div>
  );
}

function Narrative({ result }) {
  const [state, setState] = useState({ loading: false });
  const run = async () => {
    setState({ loading: true });
    try {
      const r = await fetch('/api/narrative', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ report: result.report, findings: result.findings }),
      });
      const d = await r.json();
      setState(r.ok ? { data: d } : { error: d.error });
    } catch (e) {
      setState({ error: e.message });
    }
  };
  return (
    <div className="stack no-print" style={{ marginTop: 16 }}>
      <div className="row between">
        <h3 style={{ margin: 0 }}>Plain-language summary (optional LLM)</h3>
        <button className="btn sm" onClick={run} disabled={state.loading}>
          {state.loading ? <span className="spinner" /> : <Sparkles size={13} />} Generate
        </button>
      </div>
      <div className="tiny dim">Written by an LLM from the structured findings only (the image is not sent), then automatically checked for unsupported findings and treatment advice.</div>
      {state.error && <div className="callout err small">{state.error}</div>}
      {state.data && (
        <>
          <div className={`callout ${state.data.grounding.passed ? 'ok' : 'err'} small row`}>
            {state.data.grounding.passed ? <ShieldCheck size={15} /> : <ShieldAlert size={15} />}
            {state.data.grounding.passed
              ? `Grounding check passed (${state.data.grounding.checked_sentences} sentences, ${state.data.model}).`
              : `Grounding check FAILED — ${state.data.grounding.violations.length} unsupported statement(s). Do not use this text.`}
          </div>
          <div className="callout small" style={{ opacity: state.data.grounding.passed ? 1 : 0.6 }}>{state.data.narrative}</div>
          {state.data.grounding.violations.map((v, i) => (
            <div key={i} className="tiny" style={{ color: 'var(--pos)' }}>• {v.type}: “{v.term}” in “{v.sentence}”</div>
          ))}
        </>
      )}
    </div>
  );
}

export default function Report({ result, onSelect }) {
  const r = result.report;
  if (!r) return <div className="section callout err">{result.message || 'No report available.'}</div>;
  return (
    <div className="section report">
      <div className="row between no-print" style={{ marginBottom: 10 }}>
        <div className="row"><TriageChip level={r.triage.level} /><span className="tiny dim mono">#{r.report_id}</span></div>
        <div className="row">
          <button className="btn ghost sm" title="Copy text" onClick={() => navigator.clipboard.writeText(r.text)}><Copy size={14} /></button>
          <button className="btn ghost sm" title="Download .txt" onClick={() => download(`neuroscan_${r.report_id}.txt`, r.text)}><Download size={14} /></button>
          <button className="btn ghost sm" title="Download full JSON (report + evidence)"
            onClick={() => download(`neuroscan_${r.report_id}.json`, JSON.stringify({ report: r, findings: result.findings, quality: result.quality, anatomy: { measurements: result.anatomy.measurements } }, null, 2), 'application/json')}>
            JSON
          </button>
          <button className="btn ghost sm" title="Print" onClick={() => window.print()}><Printer size={14} /></button>
        </div>
      </div>

      <div className="print-only" style={{ marginBottom: 12 }}>
        <h2>NeuroScan AI — automated chest radiograph analysis (research prototype)</h2>
        <div>Study: {result.reference || r.report_id} · Generated {r.generated_utc}</div>
      </div>

      <h3>Examination</h3>
      <div className="small">{r.exam}. {r.technique}</div>
      <h3>Image quality</h3>
      <div className="small">{r.image_quality}</div>
      <h3>Findings</h3>
      {r.sections.map((sec) => (
        <div key={sec.system} style={{ marginBottom: 8 }}>
          <div className="small" style={{ fontWeight: 600, marginBottom: 2 }}>{sec.title}</div>
          {sec.statements.map((s, i) => <Statement key={i} s={s} onSelect={onSelect} />)}
        </div>
      ))}
      <h3>Impression</h3>
      <ol style={{ paddingLeft: 18 }}>
        {r.impression.map((imp, i) => (
          <li key={i} className="small" style={{ marginBottom: 3, color: imp.priority === 'urgent' ? 'var(--urgent)' : undefined, fontWeight: imp.priority === 'urgent' ? 600 : 400 }}>{imp.text}</li>
        ))}
      </ol>
      <h3>Recommendations</h3>
      <ul style={{ paddingLeft: 18 }}>{r.recommendations.map((x, i) => <li key={i} className="small">{x}</li>)}</ul>
      <h3>Limitations</h3>
      <ul style={{ paddingLeft: 18 }}>{r.limitations.map((x, i) => <li key={i} className="small muted">{x}</li>)}</ul>
      <div className="callout warn tiny" style={{ marginTop: 12 }}>{r.disclaimer}</div>
      <div className="tiny dim" style={{ marginTop: 6 }}>Generator: {r.generator}. Click any sentence to see its evidence.</div>
      <Narrative result={result} />
    </div>
  );
}
