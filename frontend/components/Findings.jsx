import { Fragment, useState } from 'react';
import { fmt, pct } from '@/lib/api';

const COLOR = { positive: 'var(--pos)', indeterminate: 'var(--ind)', negative: 'var(--neg)' };

function ScoreBar({ f }) {
  const [lo, hi] = f.interval;
  return (
    <div className="bar" title={`score ${fmt(f.score, 3)} · interval ${fmt(lo)}–${fmt(hi)} · operating point 0.50`}>
      <div className="band" style={{ left: `${lo * 100}%`, width: `${Math.max(0.5, (hi - lo) * 100)}%`, background: COLOR[f.status] }} />
      <div className="op" />
      <div className="pt" style={{ left: `${f.score * 100}%`, background: COLOR[f.status] }} />
    </div>
  );
}

export default function Findings({ result, selected, onSelect }) {
  const [showAll, setShowAll] = useState(false);
  const [open, setOpen] = useState(null);
  const all = result.findings || [];
  const flagged = all.filter((f) => f.status !== 'negative');
  const rows = showAll ? all : flagged;
  const u = result.uncertainty || {};

  return (
    <>
      <div className="section stack">
        {result.status === 'forced' && (
          <div className="callout err">Quality checks failed but analysis was forced. Treat every output below as unreliable.</div>
        )}
        <div className="row wrap" style={{ gap: 14 }}>
          <span className="small"><b style={{ color: 'var(--pos)' }}>{all.filter((f) => f.status === 'positive').length}</b> detected</span>
          <span className="small"><b style={{ color: 'var(--ind)' }}>{u.indeterminate_count ?? 0}</b> indeterminate</span>
          <span className="small"><b style={{ color: 'var(--neg)' }}>{all.filter((f) => f.status === 'negative').length}</b> not detected</span>
          <span className="grow" />
          <label className="chk"><input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> show all {all.length}</label>
        </div>
        {u.refer_to_radiologist && (
          <div className="callout warn small">Refer to radiologist: {result.triage?.reason}</div>
        )}
        <div className="tiny dim">
          Score: ensemble mean on an operating-point-normalised scale (dashed line = 0.50 = each model's operating threshold).
          Band: mean ± {result.model?.uncertainty?.interval?.split(';')[0]?.replace('mean ± ', '') || 'σ'} across
          models × test-time augmentations. Click a row for its heatmap.
        </div>
      </div>

      {rows.length === 0 && <div className="section small muted">No finding above the operating point. Tick “show all” to inspect every score.</div>}
      {rows.map((f) => (
        <div key={f.label} className={`frow ${selected === f.label ? 'sel' : ''}`}
          onClick={() => { onSelect(f.label); setOpen(open === f.label ? null : f.label); }}>
          <div className="row between">
            <span className="fname">{f.display}</span>
            <span className="row">
              {f.disagreement && <span className="tiny" style={{ color: 'var(--ind)' }} title="Ensemble members disagree">⚠ disagreement</span>}
              <span className="mono small">{fmt(f.score)}</span>
              <span className={`status ${f.status}`}>{f.status === 'indeterminate' ? 'indet.' : f.status === 'positive' ? 'detected' : 'not det.'}</span>
            </span>
          </div>
          <ScoreBar f={f} />
          {f.regions?.length > 0 && f.status !== 'negative' && (
            <div className="tiny muted" style={{ marginTop: 4 }}>
              Attention: {f.regions.map((r) => `${r.name} ${Math.round(r.fraction * 100)}%`).join(' · ')}
            </div>
          )}
          {open === f.label && (
            <dl className="kv" style={{ marginTop: 8 }} onClick={(e) => e.stopPropagation()}>
              <dt>Interval</dt><dd>{fmt(f.interval[0], 3)} – {fmt(f.interval[1], 3)} (σ {fmt(f.std, 3)}, n={f.n_samples})</dd>
              <dt>Entropy</dt><dd>{fmt(f.entropy, 3)} bits</dd>
              {f.calibrated_probability != null && <><dt>Calibrated p</dt><dd>{pct(f.calibrated_probability)}</dd></>}
              {Object.entries(f.member_scores).map(([m, v]) => (
                <Fragment key={m}><dt>{m.replace('xrv-densenet121-', 'xrv/')}</dt><dd>{fmt(v, 3)}</dd></Fragment>
              ))}
              {f.boxes?.length > 0 && <><dt>Regions</dt><dd>{f.boxes.length} heatmap component(s)</dd></>}
            </dl>
          )}
        </div>
      ))}
    </>
  );
}
