"""Déduction semestre/année depuis le shortname, nettoyage du nom, regroupement."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

# Exemple : "ABC1234-2526" -> code ABC1234, semestre 1 (1er chiffre du numéro), 2025-2026.
SHORTNAME_RE = re.compile(
    r"^\s*(?P<code>(?P<letters>[A-Za-z]{1,8})(?P<digits>\d{1,6})[A-Za-z]{0,3})"
    r"\s*[-_ ]\s*(?P<y1>\d{2})(?P<y2>\d{2})(?!\d)"
)
CODE_ONLY_RE = re.compile(r"^\s*(?P<code>[A-Za-z]{1,8}\d{1,6}[A-Za-z]{0,3})(?![A-Za-z0-9])")


@dataclass(frozen=True)
class ShortnameInfo:
    code: str | None
    semester: int | None
    year_start: int | None
    year_end: int | None


def parse_shortname(shortname: str | None) -> ShortnameInfo:
    s = shortname or ""
    m = SHORTNAME_RE.match(s)
    if m:
        y1, y2 = int(m["y1"]), int(m["y2"])
        if (y1 + 1) % 100 == y2:
            first_digit = int(m["digits"][0])
            return ShortnameInfo(
                code=m["code"].upper(),
                semester=first_digit or None,
                year_start=2000 + y1,
                year_end=2000 + y1 + 1,
            )
    m = CODE_ONLY_RE.match(s)
    return ShortnameInfo(code=m["code"].upper() if m else None, semester=None, year_start=None, year_end=None)


_SEP = r"[\s\-–—:_|/.]*"


def clean_display_name(fullname: str | None, shortname: str | None = None) -> str:
    """Retire le préfixe code (avec ou sans année) et les groupes entre parenthèses/crochets."""
    original = (fullname or "").strip()
    name = original
    candidates = []
    if shortname and re.search(r"\d", shortname):  # « SPORT » n'est pas un code à retirer
        candidates.append(re.escape(shortname.strip()))
    info = parse_shortname(shortname)
    if info.code:
        candidates.append(re.escape(info.code) + r"(?:\s*[-_ ]\s*\d{4})?")
    candidates.append(r"[A-Za-z]{1,8}\d{1,6}[A-Za-z]{0,3}(?:\s*[-_]\s*\d{4})?(?=[\s\-–—:_|])")
    for pat in candidates:
        new = re.sub(rf"^\s*(?:{pat}){_SEP}", "", name, count=1, flags=re.IGNORECASE)
        if new != name:
            name = new
            break
    return _strip_groups(name) or _strip_groups(original) or original or (shortname or "Cours sans nom")


def _strip_groups(name: str) -> str:
    """Supprime (…) et […] — répété pour les imbrications simples."""
    for _ in range(3):
        name = re.sub(r"\s*[\(\[][^\(\)\[\]]*[\)\]]", "", name)
    return re.sub(r"\s+", " ", name).strip(" -–—:_|/")


def academic_year_start(today: date) -> int:
    """L'année universitaire commence le 1er août."""
    return today.year if today.month >= 8 else today.year - 1


@dataclass(frozen=True)
class Group:
    key: str
    label: str
    order: tuple


def course_group(semester: int | None, year_start: int | None, today: date) -> Group:
    current = academic_year_start(today)
    if year_start is None:
        return Group("autres", "Autres cours", (3, 0, 0))
    years = f"{year_start}-{year_start + 1}"
    sem = f"S{semester}" if semester else "Semestre ?"
    label = f"{sem} · {years}" + (" (année en cours)" if year_start == current else "")
    if year_start == current:
        order = (0, 0, semester or 99)
    elif year_start > current:
        order = (1, year_start, semester or 99)
    else:
        order = (2, -year_start, -(semester or 0))
    return Group(f"{year_start}-S{semester or 0}", label, order)
