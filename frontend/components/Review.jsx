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

  if (!result.study_id) return <div className="section note">Study was not stored; review unavailable.</div>;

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
      <p className="small muted">
        Human-in-the-loop feedback: record whether you agree with each AI-flagged finding. Aggregated agreement is an
        ongoing, human-labelled audit of the model and a source of hard examples for retraining.
      </p>
      {flagged.length === 0 && <div className="note">No findings were flagged by the model.</div>}
      {flagged.map((f) => (
        <div key={f.label} className="verdict-row">
          <span className="row wrap">{f.display} <span className={`chip ${f.status}`}>{f.status === 'positive' ? 'detected' : 'indet.'}</span></span>
          <span className="verdicts" role="group" aria-label={`Your verdict on ${f.display}`}>
            {['agree', 'disagree', 'unsure'].map((v) => (
              <button key={v} type="button" className={`btn sm verdict ${verdicts[f.label] === v ? 'on' : ''}`} aria-pressed={verdicts[f.label] === v}
                onClick={() => setVerdicts({ ...verdicts, [f.label]: v })}>{v}</button>
            ))}
          </span>
        </div>
      ))}
      <div>
        <label className="field-label" htmlFor="rv-missed">Findings the model missed</label>
        <select id="rv-missed" name="missed" multiple value={missed} onChange={(e) => setMissed([...e.target.selectedOptions].map((o) => o.value))} className="multi">
          {others.map((f) => <option key={f.label} value={f.label}>{f.display}</option>)}
        </select>
      </div>
      <div>
        <label className="field-label" htmlFor="rv-reviewer">Reviewer</label>
        <input id="rv-reviewer" name="reviewer" type="text" autoComplete="off" placeholder="Initials or role" value={reviewer} onChange={(e) => setReviewer(e.target.value)} maxLength={64} />
      </div>
      <div>
        <label className="field-label" htmlFor="rv-note">Note</label>
        <textarea id="rv-note" name="note" rows={3} placeholder="Optional" value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} />
      </div>
      <button type="button" className="btn primary" onClick={save} disabled={!Object.keys(verdicts).length && !missed.length && !note}>Save review</button>
      {msg && <div className={`callout ${msg.ok ? 'ok' : 'err'}`} role="status">{msg.text}</div>}
      {result.reviews?.length > 0 && (
        <div className="history">
          <h3 className="panel-title">Previous reviews</h3>
          {result.reviews.map((r, i) => (
            <div key={i} className="history-item">
              <span><span className="who">{r.reviewer}</span>{' '}<time dateTime={r.created_utc}>{r.created_utc}</time></span>
              <span>{Object.entries(r.verdicts).map(([k, v]) => `${k}=${v}`).join(', ') || 'no verdicts'}</span>
              {r.missed_findings?.length ? <span>Missed: {r.missed_findings.join(', ')}</span> : null}
              {r.note ? <span>“{r.note}”</span> : null}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
