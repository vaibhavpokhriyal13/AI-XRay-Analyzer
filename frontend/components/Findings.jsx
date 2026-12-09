import { Fragment, useState } from 'react';
import { fmt, pct } from '@/lib/api';

const STATUS_LABEL = { positive: 'detected', indeterminate: 'indet.', negative: 'not det.' };

function ScoreBar({ f }) {
  const [lo, hi] = f.interval;
  return (
    <span className="bar" title={`score ${fmt(f.score, 3)}, interval ${fmt(lo)} to ${fmt(hi)}, operating point 0.50`} aria-hidden="true">
      <span className="band" style={{ left: `${lo * 100}%`, width: `${Math.max(0.5, (hi - lo) * 100)}%` }} />
      <span className="op" />
      <span className="pt" style={{ left: `${f.score * 100}%` }} />
    </span>
  );
}

// The model's latest reading of one finding beside the reader's latest verdict on it.
function Reading({ f, reviews }) {
  const last = [...(reviews || [])].reverse().find((r) => r.verdicts && r.verdicts[f.label]);
  return (
    <div className="reading-panel" aria-live="polite">
      <div className="stack-tight">
        <span className="reading-name">{f.display}</span>
        <span className={`chip ${f.status}`}>{STATUS_LABEL[f.status]}</span>
      </div>
      <span className="reading" aria-label={`score ${fmt(f.score)}`}>{fmt(f.score)}</span>
      <dl className="reading-meta">
        <div><dt>Interval</dt><dd>{fmt(f.interval[0])} to {fmt(f.interval[1])}</dd></div>
        <div><dt>Calibrated p</dt><dd>{f.calibrated_probability != null ? pct(f.calibrated_probability) : 'not shown'}</dd></div>
        <div><dt>Reader</dt><dd className={last ? 'person' : 'muted'}>{last ? `${last.verdicts[f.label]}, ${last.reviewer}` : 'not reviewed'}</dd></div>
      </dl>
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
  const current = all.find((f) => f.label === selected);

  return (
    <>
      {current && <Reading f={current} reviews={result.reviews} />}
      <div className="section stack">
        {result.status === 'forced' && (
          <div className="callout err">Quality checks failed but analysis was forced. Treat every output below as unreliable.</div>
        )}
        <div className="counts small">
          <span className="count positive"><b>{all.filter((f) => f.status === 'positive').length}</b>detected</span>
          <span className="count"><b>{u.indeterminate_count ?? 0}</b>indeterminate</span>
          <span className="count negative"><b>{all.filter((f) => f.status === 'negative').length}</b>not detected</span>
          <span className="grow" />
          <label className="chk"><input type="checkbox" name="show-all" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> show all {all.length}</label>
        </div>
        {u.refer_to_radiologist && (
          <div className="callout warn">Refer to radiologist: {result.triage?.reason}</div>
        )}
        <p className="note">
          Score: ensemble mean on an operating-point-normalised scale (dashed line = 0.50 = each model&apos;s operating threshold).
          Band: mean ± {result.model?.uncertainty?.interval?.split(';')[0]?.replace('mean ± ', '') || 'σ'} across
          models × test-time augmentations. Click a row for its heatmap.
        </p>
      </div>

      {rows.length === 0 && <div className="section note">No finding above the operating point. Tick “show all” to inspect every score.</div>}
      <div className="frow-list">
      {rows.map((f) => (
        <div key={f.label} className="frow-wrap">
          <button type="button" className="frow" aria-pressed={selected === f.label} aria-expanded={open === f.label}
            onClick={() => { onSelect(f.label); setOpen(open === f.label ? null : f.label); }}>
            <span className="frow-head">
              <span className="fname">{f.display}</span>
              <span className="fscore">{fmt(f.score)}</span>
              <span className={`chip ${f.status}`}>{STATUS_LABEL[f.status]}</span>
            </span>
            <ScoreBar f={f} />
            {f.disagreement && <span className="fdetail">Ensemble members disagree</span>}
            {f.regions?.length > 0 && f.status !== 'negative' && (
              <span className="fdetail">
                Attention: {f.regions.map((r) => `${r.name} ${Math.round(r.fraction * 100)}%`).join(', ')}
              </span>
            )}
          </button>
          {open === f.label && (
            <dl className="kv frow-detail">
              <dt>Interval</dt><dd>{fmt(f.interval[0], 3)} to {fmt(f.interval[1], 3)} (σ {fmt(f.std, 3)}, n={f.n_samples})</dd>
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
      </div>
    </>
  );
}
