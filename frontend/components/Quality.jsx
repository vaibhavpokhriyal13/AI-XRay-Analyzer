import { Fragment } from 'react';
import { fmt } from '@/lib/api';

const ICON = { pass: '✓', warn: '!', fail: '✕' };
const COL = { pass: 'var(--neg)', warn: 'var(--ind)', fail: 'var(--pos)' };

export default function Quality({ result }) {
  const qc = result.quality;
  const ctr = result.anatomy?.measurements?.ctr;
  const checks = result.anatomy?.checks || {};
  return (
    <>
      <div className="section stack">
        <div className="row between">
          <b className="small">Input quality & out-of-distribution gate</b>
          <span className="status" style={{ color: COL[qc.overall], background: 'var(--panel-2)' }}>{qc.overall}</span>
        </div>
        {qc.checks.map((c) => (
          <div key={c.check} className="row small" style={{ alignItems: 'flex-start' }}>
            <span className="mono" style={{ color: COL[c.status], width: 14 }}>{ICON[c.status]}</span>
            <span className="grow"><b>{c.check.replace(/_/g, ' ')}</b> <span className="muted">— {c.detail}</span></span>
          </div>
        ))}
        <div className="tiny dim">Studies failing a check are not analysed (no findings are shown) unless explicitly forced.</div>
      </div>

      <div className="section stack">
        <b className="small">Anatomy (ChestX-Det segmentation)</b>
        <dl className="kv">
          <dt>Right lung area</dt><dd>{fmt((checks.lung_area_fraction?.right ?? 0) * 100, 1)}% of image</dd>
          <dt>Left lung area</dt><dd>{fmt((checks.lung_area_fraction?.left ?? 0) * 100, 1)}% of image</dd>
          <dt>Cardiac area</dt><dd>{fmt((checks.heart_area_fraction ?? 0) * 100, 1)}% of image</dd>
          {ctr && <>
            <dt>CTR (approx.)</dt><dd style={{ color: ctr.value > 0.5 ? 'var(--ind)' : undefined }}>{fmt(ctr.value, 3)}</dd>
            <dt>Heart / thorax</dt><dd>{ctr.heart_width_px} / {ctr.thoracic_width_px} px @512</dd>
          </>}
        </dl>
        {ctr && <div className="tiny dim">{ctr.method}. {ctr.reference}.</div>}
      </div>

      {Object.keys(result.image?.dicom || {}).length > 0 && (
        <div className="section stack">
          <b className="small">DICOM acquisition (non-identifying tags only)</b>
          <dl className="kv">
            {Object.entries(result.image.dicom).map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{Array.isArray(v) ? v.join(' × ') : v}</dd></Fragment>)}
          </dl>
        </div>
      )}

      <div className="section stack">
        <b className="small">Pipeline timings (CPU)</b>
        <dl className="kv">
          {Object.entries(result.timings_ms || {}).map(([k, v]) => (
            <Fragment key={k}><dt>{k.replace('_ms', '')}</dt><dd>{fmt(v, 0)} ms</dd></Fragment>
          ))}
        </dl>
      </div>
    </>
  );
}
