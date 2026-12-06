# Research notes — design rationale & contributions

Material for the report's methodology and discussion chapters.

## 1. Contributions you can claim (all implemented in this repository)

1. **Leak-free multi-label CXR training protocol** with patient-level splits, validation-only calibration and
   thresholding, and patient-clustered bootstrap confidence intervals.
2. **Cross-institution ensemble uncertainty.** The ensemble members were trained on data from different hospitals
   and countries (NIH, Stanford CheXpert, MIMIC-CXR, PadChest), so their disagreement approximates sensitivity to
   dataset shift, not just optimisation noise. Scores are put on a common, operating-point-normalised scale so
   members with different thresholds can be averaged. Findings whose interval straddles the operating point are
   reported as *indeterminate* rather than forced into positive/negative.
3. **Anatomy-grounded explanations.** Grad-CAM++ heatmaps are attributed to segmented lung zones and the cardiac
   silhouette, so the report says *where* the model looked in anatomical terms; the CTR is measured independently
   and **cross-checked** against the cardiomegaly classifier (discordance is reported, not hidden).
4. **Hook-free, head-only Grad-CAM.** Because every model exposes `forward_features`/`forward_head`, the feature
   map is computed once and gradients go only through the classifier head. Heatmaps for all 18 labels cost
   ~0.3 s on a CPU, which is what makes per-finding explanations practical in the UI.
5. **Anatomy-plausibility OOD gate.** The system refuses to classify images in which it cannot segment two lungs
   and a heart, plus simple acquisition checks, instead of returning confident nonsense for arbitrary images.
6. **Evidence-linked reporting with an LLM hallucination guard.** The clinical report is rendered
   deterministically from structured outputs (each sentence carries its evidence). An optional LLM writes a
   lay summary from those facts only, and a rule-based checker rejects any mention of findings the model did not
   flag, out-of-scope diagnoses, or treatment advice.
7. **Human-in-the-loop audit.** Radiologist agreement per finding is stored and aggregated — a live, human-labelled
   estimate of precision that is independent of the NLP-mined training labels.

## 2. Known limitations (state them in the report)

* NIH labels are NLP-mined; several classes (e.g. Infiltration, Pneumonia) have low label accuracy. AUROC against
  noisy labels under-/over-estimates true performance.
* Single frontal view; no priors, lateral view or clinical history.
* Grad-CAM resolution is the backbone's final feature map (7×7 at 224 px) — heatmaps are coarse and centre-biased;
  they show influence, not lesion boundaries. Localization metrics quantify this.
* Zone attribution gives the cardiac silhouette priority where it overlaps the lungs (retrocardiac region).
* CTR is computed from segmentation extents; AP projections magnify the heart.
* The pretrained `all`/`nih` ensemble members saw NIH images during their training: never evaluate them on NIH.
* The operating points of the pretrained members come from their authors and are not re-tuned on local data.
* Uncertainty intervals are heuristic (mean ± zσ), not calibrated coverage intervals. Experiment E7 tests
  whether they are informative.

## 3. Ethical & regulatory framing

* Intended use is research and education only. Under the EU MDR / US FDA frameworks, software that provides
  diagnostic findings is a medical device; this system has no such clearance and must not be used on patients.
* No patient-identifying data is stored; DICOM patient tags are not extracted.
* Dataset bias: NIH ChestX-ray14 comes from one US hospital system; performance on other populations, pediatric
  patients and different scanners is unknown.

## 4. Key references

* Wang X. et al. *ChestX-ray8: Hospital-scale chest X-ray database and benchmarks.* CVPR 2017.
* Rajpurkar P. et al. *CheXNet.* arXiv:1711.05225, 2017.
* Irvin J. et al. *CheXpert.* AAAI 2019.
* Cohen J.P. et al. *TorchXRayVision: A library of chest X-ray datasets and models.* MIDL 2022.
* Ridnik T. et al. *Asymmetric Loss for Multi-Label Classification.* ICCV 2021.
* Selvaraju R. et al. *Grad-CAM.* ICCV 2017; Chattopadhay A. et al. *Grad-CAM++.* WACV 2018.
* Guo C. et al. *On Calibration of Modern Neural Networks.* ICML 2017.
* Lakshminarayanan B. et al. *Deep Ensembles.* NeurIPS 2017; Gal Y., Ghahramani Z. *MC Dropout.* ICML 2016.
* Oakden-Rayner L. *Exploring large-scale public medical image datasets.* Academic Radiology 2020.
* Zech J. et al. *Variable generalization performance of a deep learning model to detect pneumonia in chest
  radiographs.* PLOS Medicine 2018 (shortcut learning / site effects).
* Saporta A. et al. *Benchmarking saliency methods for chest X-ray interpretation.* Nature Machine Intelligence 2022.
* Liu Z. et al. *ConvNeXt.* CVPR 2022; Tan M., Le Q. *EfficientNetV2.* ICML 2021.
