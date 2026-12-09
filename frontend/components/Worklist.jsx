import { useRef, useState } from 'react';
import { Trash2, UploadCloud } from 'lucide-react';

const TRIAGE_LABEL = {
  urgent: 'Urgent',
  abnormal: 'Abnormal',
  review: 'Review',
  no_finding_detected: 'No finding',
  rejected: 'Rejected',
};

export function TriageChip({ level }) {
  return <span className={`chip ${level}`}>{TRIAGE_LABEL[level] || level}</span>;
}

export default function Worklist({ studies, activeId, onSelect, onDelete, onUpload, busy, ready }) {
  const input = useRef(null);
  const [over, setOver] = useState(false);
  const [reference, setReference] = useState('');
  const disabled = !ready || busy;

  const pick = (files) => {
    if (files && files[0]) onUpload(files[0], reference.trim());
  };

  return (
    <>
      <div className="panel-h">New study</div>
      <div className="section stack">
        <div
          className={`drop ${over ? 'over' : ''}`}
          role="button"
          tabIndex={disabled ? -1 : 0}
          aria-disabled={disabled}
          aria-label="Upload a chest X-ray"
          onClick={() => !disabled && input.current?.click()}
          onKeyDown={(e) => { if (!disabled && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); input.current?.click(); } }}
          onDragOver={(e) => { e.preventDefault(); setOver(true); }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); if (!disabled) pick(e.dataTransfer.files); }}
        >
          {busy ? (
            <div className="loading-row" role="status"><span className="spinner" aria-hidden="true" /> Analysing…</div>
          ) : (
            <>
              <UploadCloud size={22} className="drop-icon" aria-hidden="true" />
              <div className="drop-title">Drop a chest X-ray</div>
              <div className="note">DICOM (.dcm), PNG or JPEG, frontal PA/AP</div>
            </>
          )}
          <input ref={input} type="file" hidden accept=".dcm,.dicom,image/png,image/jpeg,image/bmp,image/tiff,application/dicom"
            onChange={(e) => { pick(e.target.files); e.target.value = ''; }} />
        </div>
        <div>
          <label className="field-label" htmlFor="study-ref">Study reference</label>
          <input id="study-ref" name="reference" type="text" autoComplete="off" placeholder="Pseudonymous, optional" value={reference}
            onChange={(e) => setReference(e.target.value)} maxLength={64} />
        </div>
        <div className="note">Do not enter names or other identifiers. DICOM headers are read only for modality and view position.</div>
      </div>

      <div className="panel-h">
        Worklist <span className="muted">sorted by AI triage</span>
      </div>
      {studies.length === 0 && <div className="section note">No studies yet. Drop a chest X-ray above to start one.</div>}
      <div className="worklist">
      {studies.map((s) => (
        <div key={s.id} className="study" aria-current={s.id === activeId ? 'true' : undefined} onClick={() => onSelect(s.id)}
          role="button" tabIndex={0} onKeyDown={(e) => e.key === 'Enter' && onSelect(s.id)}>
          <span className="study-ref">{s.reference || `Study ${s.id.slice(0, 6)}`}</span>
          <button type="button" className="btn ghost sm" title="Delete study" aria-label="Delete study"
            onClick={(e) => { e.stopPropagation(); if (confirm('Delete this study and its reviews?')) onDelete(s.id); }}>
            <Trash2 size={14} aria-hidden="true" />
          </button>
          <span className="study-meta">
            <TriageChip level={s.triage} />
            <time className="study-time mono" dateTime={s.created_utc}>{s.created_utc.replace('T', ' ').slice(0, 16)}</time>
          </span>
          <div className="study-sum">
            {s.summary.filter((f) => f.status === 'positive').map((f) => f.display).join(', ') ||
              (s.status === 'rejected' ? 'Failed quality checks' : 'No finding above operating point')}
            {s.n_reviews > 0 && <>{', '}<span className="person">reviewed</span></>}
          </div>
        </div>
      ))}
      </div>
    </>
  );
}
