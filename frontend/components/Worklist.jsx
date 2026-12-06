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
  return <span className={`tri ${level}`}>{TRIAGE_LABEL[level] || level}</span>;
}

export default function Worklist({ studies, activeId, onSelect, onDelete, onUpload, busy, ready }) {
  const input = useRef(null);
  const [over, setOver] = useState(false);
  const [reference, setReference] = useState('');

  const pick = (files) => {
    if (files && files[0]) onUpload(files[0], reference.trim());
  };

  return (
    <>
      <div className="panel-h">New study</div>
      <div className="section stack">
        <div
          className={`drop ${over ? 'over' : ''}`}
          onClick={() => ready && !busy && input.current?.click()}
          onDragOver={(e) => { e.preventDefault(); setOver(true); }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); if (ready && !busy) pick(e.dataTransfer.files); }}
          style={{ opacity: ready ? 1 : 0.5 }}
        >
          {busy ? (
            <div className="row" style={{ justifyContent: 'center' }}><span className="spinner" /> Analysing…</div>
          ) : (
            <>
              <UploadCloud size={22} style={{ color: 'var(--accent)' }} />
              <div style={{ fontWeight: 600, marginTop: 4 }}>Drop a chest X-ray</div>
              <div className="tiny dim">DICOM (.dcm), PNG or JPEG · frontal PA/AP</div>
            </>
          )}
          <input ref={input} type="file" hidden accept=".dcm,.dicom,image/png,image/jpeg,image/bmp,image/tiff,application/dicom"
            onChange={(e) => { pick(e.target.files); e.target.value = ''; }} />
        </div>
        <input type="text" placeholder="Study reference (pseudonymous, optional)" value={reference}
          onChange={(e) => setReference(e.target.value)} maxLength={64} />
        <div className="tiny dim">Do not enter names or other identifiers. DICOM headers are read only for modality and view position.</div>
      </div>

      <div className="panel-h">
        Worklist <span className="dim" style={{ textTransform: 'none', letterSpacing: 0 }}>sorted by AI triage</span>
      </div>
      {studies.length === 0 && <div className="section small dim">No studies yet.</div>}
      {studies.map((s) => (
        <div key={s.id} className={`study ${s.id === activeId ? 'active' : ''}`} onClick={() => onSelect(s.id)}
          role="button" tabIndex={0} onKeyDown={(e) => e.key === 'Enter' && onSelect(s.id)}>
          <div className="row between">
            <TriageChip level={s.triage} />
            <span className="tiny dim mono">{s.created_utc.replace('T', ' ').slice(0, 16)}</span>
          </div>
          <div className="row between" style={{ marginTop: 4 }}>
            <span className="small" style={{ fontWeight: 600 }}>{s.reference || `Study ${s.id.slice(0, 6)}`}</span>
            <button className="btn ghost sm" title="Delete study"
              onClick={(e) => { e.stopPropagation(); if (confirm('Delete this study and its reviews?')) onDelete(s.id); }}>
              <Trash2 size={13} />
            </button>
          </div>
          <div className="tiny muted" style={{ marginTop: 2 }}>
            {s.summary.filter((f) => f.status === 'positive').map((f) => f.display).join(', ') ||
              (s.status === 'rejected' ? 'Failed quality checks' : 'No finding above operating point')}
            {s.n_reviews > 0 && <span className="dim"> · reviewed</span>}
          </div>
        </div>
      ))}
    </>
  );
}
