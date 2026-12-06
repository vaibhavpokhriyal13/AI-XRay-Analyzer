"""Label vocabularies and clinical metadata for each finding."""

from __future__ import annotations

# The 14 NIH ChestX-ray14 findings, in canonical order (Wang et al., CVPR 2017).
NIH_LABELS: list[str] = [
    "Atelectasis",
    "Cardiomegaly",
    "Effusion",
    "Infiltration",
    "Mass",
    "Nodule",
    "Pneumonia",
    "Pneumothorax",
    "Consolidation",
    "Edema",
    "Emphysema",
    "Fibrosis",
    "Pleural_Thickening",
    "Hernia",
]

# NIH classes that have expert bounding boxes in BBox_List_2017.csv.
NIH_BBOX_LABELS: list[str] = [
    "Atelectasis", "Cardiomegaly", "Effusion", "Infiltrate",
    "Mass", "Nodule", "Pneumonia", "Pneumothorax",
]
BBOX_NAME_TO_LABEL = {"Infiltrate": "Infiltration"}

# Human-readable names and the anatomical "system" a finding is reported under.
# 'system' drives the structure of the generated report.
FINDING_INFO: dict[str, dict] = {
    "Atelectasis": {"display": "Atelectasis", "system": "lungs"},
    "Cardiomegaly": {"display": "Cardiomegaly", "system": "cardiomediastinal"},
    "Effusion": {"display": "Pleural effusion", "system": "pleura"},
    "Infiltration": {"display": "Infiltration", "system": "lungs"},
    "Mass": {"display": "Mass", "system": "lungs"},
    "Nodule": {"display": "Nodule", "system": "lungs"},
    "Pneumonia": {"display": "Pneumonia (radiographic pattern)", "system": "lungs"},
    "Pneumothorax": {"display": "Pneumothorax", "system": "pleura"},
    "Consolidation": {"display": "Consolidation", "system": "lungs"},
    "Edema": {"display": "Pulmonary edema", "system": "lungs"},
    "Emphysema": {"display": "Emphysema", "system": "lungs"},
    "Fibrosis": {"display": "Fibrosis", "system": "lungs"},
    "Pleural_Thickening": {"display": "Pleural thickening", "system": "pleura"},
    "Hernia": {"display": "Hiatal hernia", "system": "other"},
    # Extra findings available in TorchXRayVision models
    "Lung Opacity": {"display": "Lung opacity", "system": "lungs"},
    "Lung Lesion": {"display": "Lung lesion", "system": "lungs"},
    "Fracture": {"display": "Fracture", "system": "bones"},
    "Enlarged Cardiomediastinum": {"display": "Enlarged cardiomediastinum", "system": "cardiomediastinal"},
}

SYSTEM_TITLES = {
    "lungs": "Lungs",
    "pleura": "Pleura",
    "cardiomediastinal": "Heart and mediastinum",
    "bones": "Bones",
    "other": "Other",
}


def display_name(label: str) -> str:
    return FINDING_INFO.get(label, {}).get("display", label.replace("_", " "))


def system_of(label: str) -> str:
    return FINDING_INFO.get(label, {}).get("system", "other")
