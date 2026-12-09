// Optional plain-language summary written by an LLM (Google Gemini) **from the structured
// report only** — the image is never sent. The output is then machine-checked by
// lib/grounding.js; failures are returned to the UI, never silently accepted.
import { checkGrounding } from '@/lib/grounding';

export const config = { api: { bodyParser: { sizeLimit: '1mb' } } };

export default async function handler(req, res) {
  if (req.method !== 'POST') return res.status(405).json({ error: 'Method not allowed' });
  const apiKey = process.env.GEMINI_API_KEY;
  if (!apiKey) {
    return res.status(501).json({ error: 'LLM summary disabled: set GEMINI_API_KEY in frontend/.env.local to enable it.' });
  }
  const { report, findings } = req.body || {};
  if (!report || !Array.isArray(findings)) return res.status(400).json({ error: 'report and findings are required' });

  const facts = {
    detected: findings.filter((f) => f.status === 'positive').map((f) => ({ finding: f.display, score: +f.score.toFixed(2), regions: (f.regions || []).map((r) => r.name) })),
    indeterminate: findings.filter((f) => f.status === 'indeterminate').map((f) => f.display),
    not_detected: findings.filter((f) => f.status === 'negative').map((f) => f.display),
    measurements: report.sections.flatMap((s) => s.statements.filter((x) => x.status === 'measurement' || x.status === 'discordant').map((x) => x.text)),
    image_quality: report.image_quality,
  };

  const prompt = `You explain AI chest X-ray analysis results to a layperson.
Write 4-6 short sentences in plain English using ONLY the facts in the JSON below.
Rules:
- Do not mention any condition that is not listed under "detected" or "indeterminate", except to say it was not detected.
- Do not give treatment, medication or prognosis advice. Do not invent numbers.
- Say clearly that this is an automated research tool, not a diagnosis, and that a radiologist or doctor must review the images.
- "indeterminate" means the AI was unsure.
FACTS:
${JSON.stringify(facts, null, 1)}`;

  const model = process.env.GEMINI_MODEL || 'gemini-3.5-flash-lite';
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), 25000);
  try {
    const r = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'x-goog-api-key': apiKey },
      body: JSON.stringify({ contents: [{ role: 'user', parts: [{ text: prompt }] }], generationConfig: { temperature: 0.2 } }),
      signal: ctrl.signal,
    });
    const data = await r.json();
    if (!r.ok) return res.status(502).json({ error: data?.error?.message || `LLM request failed (${r.status})` });
    const text = data?.candidates?.[0]?.content?.parts?.map((p) => p.text).join('').trim();
    if (!text) return res.status(502).json({ error: 'LLM returned no text' });
    return res.status(200).json({ narrative: text, model, grounding: checkGrounding(text, findings), facts });
  } catch (e) {
    return res.status(504).json({ error: e.name === 'AbortError' ? 'LLM request timed out' : e.message });
  } finally {
    clearTimeout(t);
  }
}
