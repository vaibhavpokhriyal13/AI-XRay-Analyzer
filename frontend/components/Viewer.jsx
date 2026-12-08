import { useEffect, useRef, useState } from 'react';
import { Flame, Square, ScanLine, Contrast, ZoomIn, ZoomOut, RotateCcw, Ruler } from 'lucide-react';
import { fmt } from '@/lib/api';

const CONTOUR_CLASS = { Heart: 'overlay-heart' };

export default function Viewer({ result, selected }) {
  const [heat, setHeat] = useState(true);
  const [opacity, setOpacity] = useState(0.8);
  const [boxes, setBoxes] = useState(true);
  const [anatomy, setAnatomy] = useState(false);
  const [calipers, setCalipers] = useState(false);
  const [invert, setInvert] = useState(false);
  const [bright, setBright] = useState(100);
  const [contrast, setContrast] = useState(100);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const drag = useRef(null);

  useEffect(() => { setZoom(1); setPan({ x: 0, y: 0 }); }, [result?.study_id]);

  if (!result) {
    return (
      <div className="viewer-wrap">
        <div className="stage idle">
          <div className="empty-stage">
            <ScanLine size={40} aria-hidden="true" />
            <div className="strong">No study open</div>
            <div className="small">Upload a radiograph or pick one from the worklist.</div>
          </div>
        </div>
      </div>
    );
  }

  const finding = result.findings?.find((f) => f.label === selected);
  const heatSrc = selected && result.heatmaps?.[selected];
  const ctr = result.anatomy?.measurements?.ctr;
  const reset = () => { setZoom(1); setPan({ x: 0, y: 0 }); setBright(100); setContrast(100); setInvert(false); };

  const onWheel = (e) => setZoom((z) => Math.min(6, Math.max(1, z * (e.deltaY < 0 ? 1.12 : 1 / 1.12))));
  const onDown = (e) => { drag.current = { x: e.clientX - pan.x, y: e.clientY - pan.y }; };
  const onMove = (e) => { if (drag.current) setPan({ x: e.clientX - drag.current.x, y: e.clientY - drag.current.y }); };
  const onUp = () => { drag.current = null; };

  return (
    <div className="viewer-wrap">
      <div className="toolbar" role="toolbar" aria-label="Viewer tools">
        <button type="button" className={`btn sm ${heat ? 'on' : ''}`} aria-pressed={heat} onClick={() => setHeat(!heat)} title="Grad-CAM++ heatmap">
          <Flame size={14} aria-hidden="true" /> Heatmap
        </button>
        <div className="opacity">
          <input type="range" name="heatmap-opacity" min={0.2} max={1} step={0.05} value={opacity} onChange={(e) => setOpacity(+e.target.value)}
            disabled={!heat} title="Heatmap opacity" aria-label="Heatmap opacity" />
        </div>
        <button type="button" className={`btn sm ${boxes ? 'on' : ''}`} aria-pressed={boxes} onClick={() => setBoxes(!boxes)} title="Heatmap-derived regions">
          <Square size={14} aria-hidden="true" /> Regions
        </button>
        <button type="button" className={`btn sm ${anatomy ? 'on' : ''}`} aria-pressed={anatomy} onClick={() => setAnatomy(!anatomy)} title="Lung & heart segmentation">
          <ScanLine size={14} aria-hidden="true" /> Anatomy
        </button>
        <button type="button" className={`btn sm ${calipers ? 'on' : ''}`} aria-pressed={calipers} onClick={() => setCalipers(!calipers)} disabled={!ctr}
          title="Cardiothoracic ratio calipers">
          <Ruler size={14} aria-hidden="true" /> CTR
        </button>
        <span className="sep" aria-hidden="true" />
        <button type="button" className={`btn sm ${invert ? 'on' : ''}`} aria-pressed={invert} onClick={() => setInvert(!invert)} title="Invert" aria-label="Invert"><Contrast size={14} aria-hidden="true" /></button>
        <button type="button" className="btn sm" onClick={() => setZoom((z) => Math.min(6, z * 1.25))} title="Zoom in" aria-label="Zoom in"><ZoomIn size={14} aria-hidden="true" /></button>
        <button type="button" className="btn sm" onClick={() => setZoom((z) => Math.max(1, z / 1.25))} title="Zoom out" aria-label="Zoom out"><ZoomOut size={14} aria-hidden="true" /></button>
        <button type="button" className="btn sm" onClick={reset} title="Reset view" aria-label="Reset view"><RotateCcw size={14} aria-hidden="true" /></button>
      </div>

      <div className="stage" onWheel={onWheel} onMouseDown={onDown} onMouseMove={onMove} onMouseUp={onUp} onMouseLeave={onUp}>
        <div className="canvas" style={{ transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})` }}>
          <img alt="radiograph" src={`data:image/png;base64,${result.image.png_base64}`} draggable={false}
            style={{ filter: `brightness(${bright}%) contrast(${contrast}%) ${invert ? 'invert(1)' : ''}` }} />
          {heat && heatSrc && (
            <img alt="" src={`data:image/png;base64,${heatSrc}`} style={{ opacity, mixBlendMode: 'screen' }} draggable={false} />
          )}
          <svg viewBox="0 0 1 1" preserveAspectRatio="none" role="img" aria-label="Overlays: heatmap regions, anatomy contours and CTR calipers">
            {anatomy && Object.entries(result.anatomy?.contours || {}).map(([k, polys]) =>
              polys.map((p, i) => (
                <polygon key={`${k}${i}`} points={p.map((q) => q.join(',')).join(' ')}
                  className={CONTOUR_CLASS[k] || 'overlay-anatomy'} strokeWidth={0.0045} />
              )))}
            {boxes && finding?.boxes?.map((b, i) => (
              <rect key={i} x={b.x} y={b.y} width={b.w} height={b.h} className="overlay-box"
                strokeWidth={0.004} strokeDasharray={i ? '0.012 0.008' : undefined} />
            ))}
            {calipers && ctr && (
              <g strokeWidth={0.003}>
                <line x1={ctr.heart_x[0]} x2={ctr.heart_x[1]} y1={ctr.heart_y} y2={ctr.heart_y} className="caliper-heart" />
                <line x1={ctr.thorax_x[0]} x2={ctr.thorax_x[1]} y1={ctr.thorax_y} y2={ctr.thorax_y} className="caliper-thorax" />
                {[...ctr.heart_x.map((x) => [x, ctr.heart_y, 'caliper-heart']), ...ctr.thorax_x.map((x) => [x, ctr.thorax_y, 'caliper-thorax'])]
                  .map(([x, y, c], i) => <line key={i} x1={x} x2={x} y1={y - 0.015} y2={y + 0.015} className={c} />)}
              </g>
            )}
          </svg>
        </div>
        <div className="hud tl">
          {result.reference || `Study ${result.study_id?.slice(0, 6) || ''}`}<br />
          {result.image.format.toUpperCase()}, {result.image.original_shape?.[1]}×{result.image.original_shape?.[0]}
          {result.image.dicom?.ViewPosition ? `, ${result.image.dicom.ViewPosition}` : ''}
        </div>
        <div className="hud tr">
          {finding ? <>{finding.display}<br /><span className="cool">score {fmt(finding.score)}</span>, {finding.status}</> : 'no finding selected'}
        </div>
        <div className="hud bl">R ← patient right is image left</div>
        <div className="hud br">
          zoom {zoom.toFixed(2)}×{calipers && ctr ? <><br />CTR ≈ {fmt(ctr.value)}</> : null}
        </div>
      </div>

      <div className="sliders">
        <label htmlFor="v-bright">Brightness</label>
        <input id="v-bright" name="brightness" type="range" min={40} max={180} value={bright} onChange={(e) => setBright(+e.target.value)} />
        <label htmlFor="v-contrast">Contrast</label>
        <input id="v-contrast" name="contrast" type="range" min={40} max={250} value={contrast} onChange={(e) => setContrast(+e.target.value)} />
        <span className="note">
          Heatmap: Grad-CAM++ on {result.model?.explainability?.computed_on}. It shows what influenced the model, not lesion borders.
        </span>
      </div>
    </div>
  );
}
