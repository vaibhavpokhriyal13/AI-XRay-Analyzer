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
    <div className="stmt-wrap">
      <button type="button" className={`stmt ${s.status}`} aria-expanded={open}
        onClick={() => { setOpen(!open); if (s.label) onSelect(s.label); }} title="Show the evidence behind this sentence">
        <span>{s.text}</span>
      </button>
      {open && <pre className="evidence">{JSON.stringify(s.evidence, null, 1)}</pre>}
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
    <div className="stack no-print narrative">
      <div className="row between">
        <h3>Plain-language summary (optional LLM)</h3>
        <button type="button" className="btn sm" onClick={run} disabled={state.loading} aria-busy={state.loading}>
          {state.loading ? <span className="spinner" aria-hidden="true" /> : <Sparkles size={14} aria-hidden="true" />} Generate
        </button>
      </div>
      <div className="note">Written by an LLM from the structured findings only (the image is not sent), then automatically checked for unsupported findings and treatment advice.</div>
      {state.error && <div className="callout err">{state.error}</div>}
      {state.data && (
        <>
          <div className={`callout ${state.data.grounding.passed ? 'ok' : 'err'} row`}>
            {state.data.grounding.passed ? <ShieldCheck size={16} aria-hidden="true" /> : <ShieldAlert size={16} aria-hidden="true" />}
            {state.data.grounding.passed
              ? `Grounding check passed (${state.data.grounding.checked_sentences} sentences, ${state.data.model}).`
              : `Grounding check FAILED: ${state.data.grounding.violations.length} unsupported statement(s). Do not use this text.`}
          </div>
          <div className={`callout ${state.data.grounding.passed ? '' : 'struck'}`}>{state.data.narrative}</div>
          {state.data.grounding.violations.length > 0 && (
            <ul className="violations">
              {state.data.grounding.violations.map((v, i) => <li key={i}>{v.type}: “{v.term}” in “{v.sentence}”</li>)}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

export default function Report({ result, onSelect }) {
  const r = result.report;
  if (!r) return <div className="section"><div className="callout err">{result.message || 'No report available.'}</div></div>;
  return (
    <div className="section report">
      <div className="row between no-print report-head">
        <div className="row"><TriageChip level={r.triage.level} /><span className="tiny cool mono">#{r.report_id}</span></div>
        <div className="row">
          <button type="button" className="btn ghost sm" title="Copy text" aria-label="Copy report text" onClick={() => navigator.clipboard.writeText(r.text)}><Copy size={14} aria-hidden="true" /></button>
          <button type="button" className="btn ghost sm" title="Download .txt" aria-label="Download report as text" onClick={() => download(`neuroscan_${r.report_id}.txt`, r.text)}><Download size={14} aria-hidden="true" /></button>
          <button type="button" className="btn ghost sm" title="Download full JSON (report + evidence)"
            onClick={() => download(`neuroscan_${r.report_id}.json`, JSON.stringify({ report: r, findings: result.findings, quality: result.quality, anatomy: { measurements: result.anatomy.measurements } }, null, 2), 'application/json')}>
            JSON
          </button>
          <button type="button" className="btn ghost sm" title="Print" aria-label="Print report" onClick={() => window.print()}><Printer size={14} aria-hidden="true" /></button>
        </div>
      </div>

      <div className="print-only">
        <h2>NeuroScan AI: automated chest radiograph analysis (research prototype)</h2>
        <div>Study: {result.reference || r.report_id}. Generated {r.generated_utc}</div>
      </div>

      <h3>Examination</h3>
      <p className="small">{r.exam}. {r.technique}</p>
      <h3>Image quality</h3>
      <p className="small">{r.image_quality}</p>
      <h3>Findings</h3>
      {r.sections.map((sec) => (
        <div key={sec.system}>
          <div className="report-sub">{sec.title}</div>
          {sec.statements.map((s, i) => <Statement key={i} s={s} onSelect={onSelect} />)}
        </div>
      ))}
      <h3>Impression</h3>
      <ol>
        {r.impression.map((imp, i) => (
          <li key={i} className={imp.priority === 'urgent' ? 'urgent' : undefined}>{imp.text}</li>
        ))}
      </ol>
      <h3>Recommendations</h3>
      <ul>{r.recommendations.map((x, i) => <li key={i}>{x}</li>)}</ul>
      <h3>Limitations</h3>
      <ul className="muted">{r.limitations.map((x, i) => <li key={i}>{x}</li>)}</ul>
      <div className="callout warn report-disclaimer">{r.disclaimer}</div>
      <div className="note">Generator: {r.generator}. Click any sentence to see its evidence.</div>
      <Narrative result={result} />
    </div>
  );
}
