import { useEffect, useState } from 'react';
import Shell from '@/components/Shell';
import { api, fmt, pct } from '@/lib/api';

function Evaluation({ ev }) {
  const m = ev.metrics;
  const t = m.test;
  const ci = (c) => (c ? `${fmt(c[0], 3)}–${fmt(c[1], 3)}` : '—');
  return (
    <div className="card">
      <h2>Held-out test evaluation · run “{ev.run}”{' '}
        <span className={`pill ${ev.in_use ? 'ready' : ''}`}>{ev.in_use ? 'in use' : 'superseded — not loaded'}</span></h2>
      <div className="small muted" style={{ marginBottom: 10 }}>
        {m.model.arch} @ {m.model.input_size}px · created {m.created_utc} · {t.n_images} images / {t.n_patients} patients ·
        bootstrap unit: {t.bootstrap?.unit} (n={t.bootstrap?.n_boot}). Calibration ({m.calibration?.method || 'temperature'} scaling) and
        thresholds were fitted on validation only.{m.note ? ` Note: ${m.note}` : ''}
      </div>
      <div className="row wrap" style={{ gap: 24, marginBottom: 12 }}>
        <div><div className="tiny muted">Macro AUROC</div><div className="mono" style={{ fontSize: 22 }}>{fmt(t.macro_auroc, 3)}</div><div className="tiny dim">95% CI {ci(t.macro_auroc_ci95)}</div></div>
        <div><div className="tiny muted">Macro AUPRC</div><div className="mono" style={{ fontSize: 22 }}>{fmt(t.macro_auprc, 3)}</div></div>
        <div><div className="tiny muted">Macro ECE (after {m.calibration?.method || 'temperature'} scaling)</div><div className="mono" style={{ fontSize: 22 }}>{fmt(t.macro_ece, 3)}</div>
          <div className="tiny dim">uncalibrated {fmt(m.test_uncalibrated_macro_ece, 3)}</div></div>
      </div>
      <table className="t">
        <thead><tr><th>Finding</th><th>n pos</th><th>AUROC</th><th>95% CI</th><th>AUPRC</th><th>Thr.</th><th>Sens</th><th>Spec</th><th>PPV</th><th>NPV</th><th>F1</th><th>ECE</th></tr></thead>
        <tbody>
          {Object.entries(t.per_label).map(([k, v]) => (
            <tr key={k}><td>{k.replace('_', ' ')}</td><td className="num">{v.n_pos}</td><td className="num">{fmt(v.auroc, 3)}</td>
              <td className="num">{ci(v.auroc_ci95)}</td><td className="num">{fmt(v.auprc, 3)}</td><td className="num">{fmt(v.threshold, 3)}</td>
              <td className="num">{pct(v.sensitivity)}</td><td className="num">{pct(v.specificity)}</td><td className="num">{pct(v.ppv)}</td>
              <td className="num">{pct(v.npv)}</td><td className="num">{fmt(v.f1, 3)}</td><td className="num">{fmt(v.ece, 3)}</td></tr>
          ))}
        </tbody>
      </table>
      {ev.localization && (
        <>
          <h2 style={{ marginTop: 16 }}>Localization vs. NIH expert boxes ({ev.localization.method})</h2>
          {ev.localization.contaminated_with_nih_training && <div className="callout err small">Model was trained on NIH images — contaminated.</div>}
          <table className="t">
            <thead><tr><th>Finding</th><th>n boxes</th><th>Pointing game</th><th>Mean IoU</th><th>Acc@IoU≥0.1</th><th>Acc@IoU≥0.25</th></tr></thead>
            <tbody>{Object.entries(ev.localization.per_class).map(([k, v]) => (
              <tr key={k}><td>{k}</td><td className="num">{v.n}</td><td className="num">{pct(v.pointing_game)}</td><td className="num">{fmt(v.mean_iou, 3)}</td>
                <td className="num">{pct(v['acc_iou@0.1'])}</td><td className="num">{pct(v['acc_iou@0.25'])}</td></tr>
            ))}</tbody>
          </table>
        </>
      )}
    </div>
  );
}

function Card() {
  const [card, setCard] = useState(null);
  const [fb, setFb] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    api.modelCard().then(setCard).catch((e) => setErr(e.message));
    api.feedback().then(setFb).catch(() => {});
  }, []);
  if (err) return <div className="page"><div className="callout err">{err}</div></div>;
  if (!card) return <div className="page row"><span className="spinner" /> Loading model card…</div>;
  return (
    <div className="page">
      <div className="card">
        <h2>Intended use</h2>
        <p className="small">{card.intended_use}</p>
        <p className="small muted" style={{ marginTop: 6 }}>{card.disclaimer}</p>
      </div>

      <div className="card">
        <h2>Ensemble members</h2>
        <div className="small muted" style={{ marginBottom: 8 }}>
          Primary (explainability) model: <b>{card.primary}</b>
          {card.primary_trained_by_this_project ? ' — trained by this project.' : ' — third-party pretrained weights; no model trained by this project is loaded yet.'}
          {card.trained_run?.name && <> Run <span className="mono">{card.trained_run.name}</span> selected: {card.trained_run.reason}.</>}
        </div>
        <table className="t">
          <thead><tr><th>Member</th><th>Architecture</th><th>Training data</th><th>Source</th><th>Labels</th></tr></thead>
          <tbody>{card.members.map((m) => (
            <tr key={m.name}><td className="mono">{m.name}</td><td>{m.description}</td><td>{m.provenance.training_data || '—'}</td>
              <td className="small">{m.provenance.source}</td><td className="small muted">{m.labels.length}: {m.labels.join(', ')}</td></tr>
          ))}</tbody>
        </table>
        {card.members.filter((m) => m.calibration).map((m) => (
          <div key={`${m.name}-cal`} className={`callout small ${m.calibration.labels_within_max_ece.length ? '' : 'err'}`} style={{ marginTop: 10 }}>
            <b className="mono">{m.name}</b> calibration: {m.calibration.method}; held-out macro ECE {fmt(m.calibration.test_macro_ece, 3)}.
            {' '}Probabilities are shown as “calibrated” only for labels with test ECE ≤ {m.calibration.max_ece} and ≥ {m.calibration.min_positives} test positives
            {m.calibration.labels_within_max_ece.length
              ? `: ${m.calibration.labels_within_max_ece.join(', ')}.`
              : ' — currently none, so the workstation shows only threshold-relative scores for this model.'}
          </div>
        ))}
        <div className="callout warn small" style={{ marginTop: 10 }}>
          Members trained on NIH ChestX-ray14 (xrv/all, xrv/nih) must not be evaluated on NIH test images. The training pipeline
          therefore initialises from CheXpert-only weights and evaluates on the official, patient-disjoint NIH test split.
        </div>
      </div>

      <div className="card">
        <h2>Methods</h2>
        <dl className="kv">
          <dt>Uncertainty</dt><dd>{card.uncertainty.method}; TTA={card.uncertainty.tta}; {card.uncertainty.interval}</dd>
          <dt>Explainability</dt><dd>{card.explainability.method} on {card.explainability.computed_on}</dd>
          <dt>Segmentation</dt><dd>{card.segmentation || 'disabled'}</dd>
          <dt>Labels</dt><dd>{card.labels.length} findings</dd>
        </dl>
      </div>

      {card.evaluations.length === 0 ? (
        <div className="card"><h2>Evaluation</h2><div className="callout warn small">{card.evaluation_note}</div></div>
      ) : card.evaluations.map((ev) => <Evaluation key={ev.run} ev={ev} />)}

      <div className="card">
        <h2>Radiologist feedback (human-in-the-loop audit)</h2>
        {!fb || fb.n_reviews_labels === 0 ? <div className="small muted">No reviews recorded yet.</div> : (
          <table className="t">
            <thead><tr><th>Finding</th><th>Agree</th><th>Disagree</th><th>Unsure</th><th>Agreement</th></tr></thead>
            <tbody>{Object.entries(fb.per_label).map(([k, v]) => (
              <tr key={k}><td>{k}</td><td className="num">{v.agree}</td><td className="num">{v.disagree}</td><td className="num">{v.unsure}</td>
                <td className="num">{v.agree + v.disagree ? pct(v.agree / (v.agree + v.disagree)) : '—'}</td></tr>
            ))}</tbody>
          </table>
        )}
      </div>
    </div>
  );
}

export default function ModelPage() {
  return <Shell title="Model card"><Card /></Shell>;
}
