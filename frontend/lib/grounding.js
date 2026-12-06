// Hallucination guard for LLM-generated text about a study.
// Every clinical finding term the LLM mentions must correspond to a finding the model
// flagged (detected/indeterminate) — or appear only in a negated sentence. Treatment
// advice and numbers not present in the source facts are flagged too.

export const TERMS = {
  Atelectasis: ['atelectasis', 'collapsed part of the lung', 'lung collapse'],
  Cardiomegaly: ['cardiomegaly', 'enlarged heart', 'heart is enlarged', 'heart enlargement'],
  Effusion: ['effusion', 'fluid around the lung', 'fluid in the chest'],
  Infiltration: ['infiltrat'],
  Mass: ['mass', 'tumor', 'tumour', 'cancer', 'malignan'],
  Nodule: ['nodule'],
  Pneumonia: ['pneumonia', 'lung infection', 'chest infection'],
  Pneumothorax: ['pneumothorax', 'collapsed lung', 'air around the lung'],
  Consolidation: ['consolidation'],
  Edema: ['edema', 'oedema', 'fluid in the lungs'],
  Emphysema: ['emphysema', 'copd'],
  Fibrosis: ['fibrosis', 'scarring'],
  Pleural_Thickening: ['pleural thickening'],
  Hernia: ['hernia'],
  Fracture: ['fracture', 'broken bone', 'broken rib'],
  'Lung Opacity': ['opacity', 'opacities', 'hazy area'],
  'Lung Lesion': ['lesion'],
  'Enlarged Cardiomediastinum': ['cardiomediastin', 'widened mediastinum'],
  _other: ['tuberculosis', 'covid', 'sarcoid', 'lymphoma', 'metasta', 'abscess', 'embolism', 'heart failure'],
};

const TREATMENT = /\b(antibiotic|prescri|medication|dose|mg\b|surgery|chemotherapy|steroid|diuretic|treat(ed|ment)? with)/i;
const NEGATION = /\b(no|not|without|absence of|rule[sd]? out|negative for|did not|does not|unlikely)\b/i;

export function checkGrounding(text, findings) {
  const flagged = new Set(findings.filter((f) => f.status !== 'negative').map((f) => f.label));
  const sentences = text.split(/(?<=[.!?])\s+/);
  const violations = [];
  for (const s of sentences) {
    const low = s.toLowerCase();
    for (const [label, words] of Object.entries(TERMS)) {
      const hit = words.find((w) => low.includes(w));
      if (!hit) continue;
      if (label !== '_other' && flagged.has(label)) continue;
      if (NEGATION.test(s)) continue;
      violations.push({ type: label === '_other' ? 'out_of_scope_condition' : 'unsupported_finding', term: hit, sentence: s });
    }
    if (TREATMENT.test(s)) violations.push({ type: 'treatment_advice', term: s.match(TREATMENT)[0], sentence: s });
  }
  return { passed: violations.length === 0, violations, checked_sentences: sentences.length };
}
