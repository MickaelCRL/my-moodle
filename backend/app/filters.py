"""Règles « pas pour moi »."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Mapping

from .textutil import fold

KINDS = {"course", "section", "keyword", "extension", "prefix", "file"}
KIND_LABELS = {
    "course": "Cours entier",
    "section": "Section",
    "keyword": "Mot-clé",
    "extension": "Extension",
    "prefix": "Préfixe de cours",
    "file": "Fichier",
}


@dataclass(frozen=True)
class Rule:
    id: int
    kind: str
    value: str
    course_id: int | None = None


def normalize_rule_value(kind: str, value: str) -> str:
    value = (value or "").strip()
    if kind == "extension":
        value = value.lower().lstrip("*").lstrip(".")
    elif kind == "prefix":
        value = value.upper()
    elif kind == "keyword":
        value = re.sub(r"\s+", " ", value)
    if not value:
        raise ValueError("Valeur de règle vide.")
    if kind not in KINDS:
        raise ValueError(f"Type de règle inconnu : {kind}")
    return value


def _norm_text(text: str | None) -> str:
    return re.sub(r"[\s_\-.]+", " ", fold(text or "")).strip()


def keyword_matches(keyword: str, *texts: str | None) -> bool:
    kw = _norm_text(keyword)
    if not kw:
        return False
    pattern = re.compile(r"(?<![a-z0-9])" + re.escape(kw) + r"(?![a-z0-9])")
    return any(pattern.search(_norm_text(t)) for t in texts if t)


def rules_from_rows(rows: Iterable[Mapping]) -> list[Rule]:
    return [Rule(r["id"], r["kind"], r["value"], r["course_id"]) for r in rows]


def course_ignore_reason(course: Mapping, rules: list[Rule]) -> str | None:
    for r in rules:
        if r.kind == "course" and str(r.value) == str(course["id"]):
            return "Cours ignoré"
        if r.kind == "prefix" and (course.get("shortname") or "").upper().startswith(r.value):
            return f"Préfixe « {r.value} »"
    return None


def _applies(rule: Rule, course_id: int) -> bool:
    return rule.course_id is None or rule.course_id == course_id


def file_ignore_reason(file: Mapping, rules: list[Rule]) -> str | None:
    course_id = file["course_id"]
    filename = file.get("filename") or ""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    for r in rules:
        if not _applies(r, course_id):
            continue
        if r.kind == "file" and r.value == file.get("key"):
            return "Fichier ignoré"
        if r.kind == "section" and r.course_id == course_id and str(r.value) == str(file.get("section_num")):
            return f"Section « {file.get('section_name') or r.value} »"
        if r.kind == "extension" and ext and ext == r.value:
            return f"Extension .{r.value}"
        if r.kind == "keyword" and keyword_matches(r.value, filename, file.get("module_name")):
            return f"Mot-clé « {r.value} »"
    return None
