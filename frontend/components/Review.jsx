import { useEffect, useState } from 'react';
import { api } from '@/lib/api';

export default function Review({ result, onSaved }) {
  const flagged = (result.findings || []).filter((f) => f.status !== 'negative');
  const others = (result.findings || []).filter((f) => f.status === 'negative');
  const [verdicts, setVerdicts] = useState({});
  const [missed, setMissed] = useState([]);
  const [note, setNote] = useState('');
  const [reviewer, setReviewer] = useState('');
  const [msg, setMsg] = useState(null);

  useEffect(() => { setVerdicts({}); setMissed([]); setNote(''); setMsg(null); }, [result.study_id]);

  if (!result.study_id) return <div className="section small muted">Study was not stored; review unavailable.</div>;

  const save = async () => {
    try {
      await api.review(result.study_id, { reviewer: reviewer || 'anonymous', verdicts, missed_findings: missed, note });
      setMsg({ ok: true, text: 'Review saved. It feeds the per-label agreement table on the model card page.' });
      onSaved?.();
    } catch (e) {
      setMsg({ ok: false, text: e.message });
    }
  };

  return (
    <div className="section stack">
      <div className="small muted">
        Human-in-the-loop feedback: record whether you agree with each AI-flagged finding. Aggregated agreement is an
        ongoing, human-labelled audit of the model and a source of hard examples for retraining.
      </div>
      {flagged.length === 0 && <div className="small dim">No findings were flagged by the model.</div>}
      {flagged.map((f) => (
        <div key={f.label} className="row between small">
          <span>{f.display} <span className={`status ${f.status}`}>{f.status === 'positive' ? 'detected' : 'indet.'}</span></span>
          <span className="row" style={{ gap: 4 }}>
            {['agree', 'disagree', 'unsure'].map((v) => (
              <button key={v} className={`btn sm ${verdicts[f.label] === v ? 'on' : ''}`}
                onClick={() => setVerdicts({ ...verdicts, [f.label]: v })}>{v}</button>
            ))}
          </span>
        </div>
      ))}
      <div>
        <div className="small" style={{ marginBottom: 4 }}>Findings the model missed</div>
        <select multiple value={missed} onChange={(e) => setMissed([...e.target.selectedOptions].map((o) => o.value))} style={{ height: 90 }}>
          {others.map((f) => <option key={f.label} value={f.label}>{f.display}</option>)}
        </select>
      </div>
      <input type="text" placeholder="Reviewer (initials / role)" value={reviewer} onChange={(e) => setReviewer(e.target.value)} maxLength={64} />
      <textarea rows={3} placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} />
      <button className="btn primary" onClick={save} disabled={!Object.keys(verdicts).length && !missed.length && !note}>Save review</button>
      {msg && <div className={`callout small ${msg.ok ? 'ok' : 'err'}`}>{msg.text}</div>}
      {result.reviews?.length > 0 && (
        <div className="stack">
          <b className="small">Previous reviews</b>
          {result.reviews.map((r, i) => (
            <div key={i} className="tiny muted">
              {r.created_utc} · {r.reviewer}: {Object.entries(r.verdicts).map(([k, v]) => `${k}=${v}`).join(', ') || '—'}
              {r.missed_findings?.length ? ` · missed: ${r.missed_findings.join(', ')}` : ''}{r.note ? ` · “${r.note}”` : ''}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
