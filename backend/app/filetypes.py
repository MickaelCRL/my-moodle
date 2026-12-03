"""Type de document deviné depuis le nom (TP, TD, cours, corrigés, examens, projets)."""
from __future__ import annotations

import re

from .textutil import fold

CATEGORY_LABELS = {
    "cours": "Cours",
    "td": "TD",
    "tp": "TP",
    "corrige": "Corrigés",
    "examen": "Examens",
    "projet": "Projets",
    "autre": "Autres",
}
CATEGORY_ORDER = ["cours", "td", "tp", "projet", "corrige", "examen", "autre"]

_B = r"(?<![a-z])"  # début de « mot » (les chiffres collés sont permis : TP2)
_E = r"(?![a-z])"

# L'ordre compte : « Corrigé TD3 » est un corrigé, « Annales partiel » un examen.
_RULES: list[tuple[str, re.Pattern]] = [
    ("corrige", re.compile(rf"{_B}(corriges?|corrigees?|corrections?|solutions?|corr|soluce)\d*{_E}")),
    # « de »/« ce » (devoir écrit…) sont exclus : trop de faux positifs en français.
    ("examen", re.compile(rf"{_B}(examens?|exams?|partiels?|annales?|controles?|ds|cc|qcm|rattrapages?|midterm)\d*{_E}")),
    ("projet", re.compile(rf"{_B}(projets?|projects?|mini projet|hackathon)\d*{_E}")),
    ("tp", re.compile(rf"{_B}(tps?|travaux pratiques|labs?|lab\d+|practicals?)\d*{_E}")),
    ("td", re.compile(rf"{_B}(tds?|travaux diriges|exercices?|exos?|exercises?|feuilles?|tutorials?)\d*{_E}")),
    ("cours", re.compile(rf"{_B}(cours|cm|chapitres?|chap|slides?|lectures?|poly|polycopies?|diapos?|supports?|seances?|intro|introduction|course)\d*{_E}")),
]


def _normalize(name: str) -> str:
    name = fold(name)
    name = re.sub(r"\.[a-z0-9]{1,5}$", "", name)  # extension
    return re.sub(r"[_\-.+()\[\],]+", " ", name)


def guess_category(*names: str | None) -> str:
    """Essaie le nom du fichier puis celui de l'activité/section."""
    for name in names:
        if not name:
            continue
        norm = _normalize(name)
        for cat, pattern in _RULES:
            if pattern.search(norm):
                return cat
    return "autre"


def extension(filename: str | None) -> str:
    m = re.search(r"\.([A-Za-z0-9]{1,8})$", filename or "")
    return m.group(1).lower() if m else ""
