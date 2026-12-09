import { useEffect, useState } from 'react';
import Shell from '@/components/Shell';
import { api, fmt, pct } from '@/lib/api';

const ci = (c) => (c ? `${fmt(c[0], 3)} to ${fmt(c[1], 3)}` : 'n/a');

function Evaluation({ ev }) {
  const m = ev.metrics;
  const t = m.test;
  const method = m.calibration?.method || 'temperature';
  return (
    <section className="page-section" aria-labelledby={`ev-${ev.run}`}>
      <div className="row wrap">
        <h2 id={`ev-${ev.run}`}>Held-out test evaluation, run “{ev.run}”</h2>
        <span className={`chip ${ev.in_use ? 'cool' : ''}`}>{ev.in_use ? 'in use' : 'superseded, not loaded'}</span>
      </div>

      <div className="readings">
        <div>
          <span className="label">Macro AUROC</span>
          <span className="reading">{fmt(t.macro_auroc, 3)}</span>
          <span className="sub">95% CI {ci(t.macro_auroc_ci95)}</span>
        </div>
        <div>
          <span className="label">Macro AUPRC</span>
          <span className="reading">{fmt(t.macro_auprc, 3)}</span>
          <span className="sub">{t.n_images} images</span>
        </div>
        <div>
          <span className="label">Macro ECE (after {method} scaling)</span>
          <span className="reading">{fmt(t.macro_ece, 3)}</span>
          <span className="sub">uncalibrated {fmt(m.test_uncalibrated_macro_ece, 3)}</span>
        </div>
      </div>

      <dl className="meta-list">
        <dt>Model</dt><dd>{m.model.arch} at {m.model.input_size}px</dd>
        <dt>Created</dt><dd className="cool mono">{m.created_utc}</dd>
        <dt>Test set</dt><dd>{t.n_images} images from {t.n_patients} patients</dd>
        <dt>Bootstrap</dt><dd>unit: {t.bootstrap?.unit}, n={t.bootstrap?.n_boot}</dd>
        <dt>Protocol</dt><dd>Calibration ({method} scaling) and thresholds were fitted on validation only.</dd>
        {m.note && <><dt>Note</dt><dd>{m.note}</dd></>}
      </dl>

      <div className="table-wrap">
        <table className="t">
          <thead><tr><th>Finding</th><th className="num">n pos</th><th className="num">AUROC</th><th className="num">95% CI</th><th className="num">AUPRC</th><th className="num">Thr.</th><th className="num">Sens</th><th className="num">Spec</th><th className="num">PPV</th><th className="num">NPV</th><th className="num">F1</th><th className="num">ECE</th></tr></thead>
          <tbody>
            {Object.entries(t.per_label).map(([k, v]) => (
              <tr key={k}><td>{k.replace('_', ' ')}</td><td className="num">{v.n_pos}</td><td className="num">{fmt(v.auroc, 3)}</td>
                <td className="num">{ci(v.auroc_ci95)}</td><td className="num">{fmt(v.auprc, 3)}</td><td className="num">{fmt(v.threshold, 3)}</td>
                <td className="num">{pct(v.sensitivity)}</td><td className="num">{pct(v.specificity)}</td><td className="num">{pct(v.ppv)}</td>
                <td className="num">{pct(v.npv)}</td><td className="num">{fmt(v.f1, 3)}</td><td className="num">{fmt(v.ece, 3)}</td></tr>
            ))}
          </tbody>
        </table>
      </div>

      {ev.localization && (
        <>
          <h3>Localization vs. NIH expert boxes ({ev.localization.method})</h3>
          {ev.localization.contaminated_with_nih_training && <div className="callout err">Model was trained on NIH images, so this benchmark is contaminated.</div>}
          <div className="table-wrap">
            <table className="t">
              <thead><tr><th>Finding</th><th className="num">n boxes</th><th className="num">Pointing game</th><th className="num">Mean IoU</th><th className="num">Acc@IoU≥0.1</th><th className="num">Acc@IoU≥0.25</th></tr></thead>
              <tbody>{Object.entries(ev.localization.per_class).map(([k, v]) => (
                <tr key={k}><td>{k}</td><td className="num">{v.n}</td><td className="num">{pct(v.pointing_game)}</td><td className="num">{fmt(v.mean_iou, 3)}</td>
                  <td className="num">{pct(v['acc_iou@0.1'])}</td><td className="num">{pct(v['acc_iou@0.25'])}</td></tr>
              ))}</tbody>
            </table>
          </div>
        </>
      )}
    </section>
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
  if (err) return <div className="page"><div className="callout err" role="alert">{err}</div></div>;
  if (!card) return <div className="page"><div className="loading-row" role="status"><span className="spinner" aria-hidden="true" /> Loading model card…</div></div>;
  return (
    <div className="page">
      <header className="page-hero">
        <span className="eyebrow">Model card</span>
        <h1>Evaluation, calibration and intended use</h1>
      </header>
      <section className="page-section">
        <h2>Intended use</h2>
        <p className="lede">{card.intended_use}</p>
        <p className="lede muted">{card.disclaimer}</p>
      </section>

      {card.evaluations.length === 0 ? (
        <section className="page-section"><h2>Evaluation</h2><div className="callout warn">{card.evaluation_note}</div></section>
      ) : card.evaluations.map((ev) => <Evaluation key={ev.run} ev={ev} />)}

      <section className="page-section">
        <h2>Ensemble members</h2>
        <p className="lede">
          Primary (explainability) model: <span className="strong">{card.primary}</span>
          {card.primary_trained_by_this_project ? ', trained by this project.' : ', third-party pretrained weights; no model trained by this project is loaded yet.'}
          {card.trained_run?.name && <> Run <span className="mono cool">{card.trained_run.name}</span> selected: {card.trained_run.reason}.</>}
        </p>
        <div className="table-wrap">
          <table className="t">
            <thead><tr><th>Member</th><th>Architecture</th><th>Training data</th><th>Source</th><th>Labels</th></tr></thead>
            <tbody>{card.members.map((m) => (
              <tr key={m.name}><td className="mono">{m.name}</td><td>{m.description}</td><td>{m.provenance.training_data || 'n/a'}</td>
                <td>{m.provenance.source}</td><td className="muted">{m.labels.length}: {m.labels.join(', ')}</td></tr>
            ))}</tbody>
          </table>
        </div>
        {card.members.filter((m) => m.calibration).map((m) => (
          <div key={`${m.name}-cal`} className={`callout calibration-note ${m.calibration.labels_within_max_ece.length ? '' : 'err'}`}>
            <span className="mono">{m.name}</span> calibration: {m.calibration.method}; held-out macro ECE {fmt(m.calibration.test_macro_ece, 3)}.
            {' '}Probabilities are shown as “calibrated” only for labels with test ECE ≤ {m.calibration.max_ece} and ≥ {m.calibration.min_positives} test positives
            {m.calibration.labels_within_max_ece.length
              ? `: ${m.calibration.labels_within_max_ece.join(', ')}.`
              : '. Currently none, so the workstation shows only threshold-relative scores for this model.'}
          </div>
        ))}
        <div className="callout warn calibration-note">
          Members trained on NIH ChestX-ray14 (xrv/all, xrv/nih) must not be evaluated on NIH test images. The training pipeline
          therefore initialises from CheXpert-only weights and evaluates on the official, patient-disjoint NIH test split.
        </div>
      </section>

      <section className="page-section">
        <h2>Methods</h2>
        <dl className="meta-list">
          <dt>Uncertainty</dt><dd>{card.uncertainty.method}; TTA={card.uncertainty.tta}; {card.uncertainty.interval}</dd>
          <dt>Explainability</dt><dd>{card.explainability.method} on {card.explainability.computed_on}</dd>
          <dt>Segmentation</dt><dd>{card.segmentation || 'disabled'}</dd>
          <dt>Labels</dt><dd>{card.labels.length} findings</dd>
        </dl>
      </section>

      <section className="page-section">
        <h2>Radiologist feedback (human-in-the-loop audit)</h2>
        {!fb || fb.n_reviews_labels === 0 ? <p className="muted">No reviews recorded yet.</p> : (
          <div className="table-wrap">
            <table className="t">
              <thead><tr><th>Finding</th><th className="num">Agree</th><th className="num">Disagree</th><th className="num">Unsure</th><th className="num">Agreement</th></tr></thead>
              <tbody>{Object.entries(fb.per_label).map(([k, v]) => (
                <tr key={k}><td>{k}</td><td className="num person">{v.agree}</td><td className="num person">{v.disagree}</td><td className="num person">{v.unsure}</td>
                  <td className="num person">{v.agree + v.disagree ? pct(v.agree / (v.agree + v.disagree)) : 'n/a'}</td></tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

export default function ModelPage() {
  return <Shell title="Model card"><div className="page-scroll"><Card /></div></Shell>;
}
