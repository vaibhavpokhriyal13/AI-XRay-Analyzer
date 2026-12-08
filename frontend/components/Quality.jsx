import { Fragment } from 'react';
import { fmt } from '@/lib/api';


export default function Quality({ result }) {
  const qc = result.quality;
  const ctr = result.anatomy?.measurements?.ctr;
  const checks = result.anatomy?.checks || {};
  return (
    <>
      <div className="section stack">
        <div className="row between">
          <h3 className="panel-title">Input quality & out-of-distribution gate</h3>
          <span className={`chip ${qc.overall}`}>{qc.overall}</span>
        </div>
        {qc.checks.map((c) => (
          <div key={c.check} className="check">
            <span className={`chip ${c.status}`}>{c.status}</span>
            <span><span className="strong">{c.check.replace(/_/g, ' ')}</span><br /><span className="muted">{c.detail}</span></span>
          </div>
        ))}
        <div className="note">Studies failing a check are not analysed (no findings are shown) unless explicitly forced.</div>
      </div>

      <div className="section stack">
        <h3 className="panel-title">Anatomy (ChestX-Det segmentation)</h3>
        <dl className="kv">
          <dt>Right lung area</dt><dd>{fmt((checks.lung_area_fraction?.right ?? 0) * 100, 1)}% of image</dd>
          <dt>Left lung area</dt><dd>{fmt((checks.lung_area_fraction?.left ?? 0) * 100, 1)}% of image</dd>
          <dt>Cardiac area</dt><dd>{fmt((checks.heart_area_fraction ?? 0) * 100, 1)}% of image</dd>
          {ctr && <>
            <dt>CTR (approx.)</dt><dd className={ctr.value > 0.5 ? 'flag' : undefined}>{fmt(ctr.value, 3)}{ctr.value > 0.5 ? ', above 0.50' : ''}</dd>
            <dt>Heart / thorax</dt><dd>{ctr.heart_width_px} / {ctr.thoracic_width_px} px @512</dd>
          </>}
        </dl>
        {ctr && <div className="note">{ctr.method}. {ctr.reference}.</div>}
      </div>

      {Object.keys(result.image?.dicom || {}).length > 0 && (
        <div className="section stack">
          <h3 className="panel-title">DICOM acquisition (non-identifying tags only)</h3>
          <dl className="kv">
            {Object.entries(result.image.dicom).map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{Array.isArray(v) ? v.join(' × ') : v}</dd></Fragment>)}
          </dl>
        </div>
      )}

      <div className="section stack">
        <h3 className="panel-title">Pipeline timings (CPU)</h3>
        <dl className="kv">
          {Object.entries(result.timings_ms || {}).map(([k, v]) => (
            <Fragment key={k}><dt>{k.replace('_ms', '')}</dt><dd>{fmt(v, 0)} ms</dd></Fragment>
          ))}
        </dl>
      </div>
    </>
  );
}
