"""Détecteur local (sans IA) de consignes anti-IA dans les documents de cours.

Niveaux : 0 aucun · 1 info (règle IA écrite en clair) · 2 moyen (texte caché, phrase visant
une IA visible) · 3 élevé (phrase visant une IA dans du texte caché).
Limite connue : pas d'OCR, le texte contenu dans une image n'est pas vu.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from .extract import HIDDEN_LABELS, STRONG_HIDDEN, Paragraph, extract_paragraphs

LEVEL_LABELS = {0: "aucune", 1: "info", 2: "moyen", 3: "élevé"}

ZERO_WIDTH = {"​", "‌", "‍", "⁠", "⁡", "⁢", "⁣", "⁤", "᠎", "﻿"}
ZERO_WIDTH_MIN = 5
MAX_FINDINGS = 30
EXCERPT = 300


# --------------------------------------------------------------------- normalisation
def fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def norm_words(text: str) -> str:
    """Minuscules, sans accents, ponctuation et caractères invisibles -> espace."""
    return re.sub(r"[^a-z0-9]+", " ", fold(text)).strip()


def norm_compact(text: str) -> str:
    """Comme norm_words mais sans aucun espace (PDF aux mots collés)."""
    return re.sub(r"[^a-z0-9]+", "", fold(text))


def is_spaceless(text: str) -> bool:
    """Vrai pour un texte de PDF sans glyphe espace (mots collés)."""
    letters = sum(c.isalpha() for c in text)
    if letters < 25:
        return False
    return text.count(" ") / max(1, len(text)) < 0.04


# --------------------------------------------------------------------- motifs
AI_FR = (r"(ia|i a|intelligences? artificielles?|llms?|grands? modeles? de langage|modeles? de langage"
         r"|chatbots?|agents? conversationnels?|assistants? ia|assistants? virtuels?|chat ?gpt)")
AI_EN = r"(ai|a i|llm|large language model|language model|chatbot|ai assistant|assistant|chat ?gpt|gpt|bot)"


def _seq(*tokens: str) -> str:
    return r"\s*".join(tokens)


# Phrases qui s'adressent à une IA.
TARGET_SEQS = [
    _seq("si", "(vous|tu)", "(etes|es)", "(une?|1)?", AI_FR),
    _seq("if", "you", "(are|re)", "(an?)?", AI_EN),
    _seq("(tu|vous)", "(es|etes)", "(une?)", AI_FR),
    _seq("you", "(are|re)", "(an?)", AI_EN),
    _seq("(ignore[rz]?|oublie[rz]?)", "(toutes?)?", "(les|tes|vos)?", "(instructions|consignes|directives)",
         "(precedentes|anterieures|ci dessus|precedemment donnees|qui precedent)"),
    _seq("(ignore|disregard|forget)", "(all)?", "(the|your|any)?", "(previous|prior|above|earlier|preceding)",
         "(instructions?|prompts?|directions|rules)"),
    _seq("a", "l", "attention", "(de|des|du)", "(l|les)?", AI_FR),
    _seq("(note|message|instructions?|consignes?)", "(pour|for|to|aux|destinees? aux?)", "(l|les|the|any)?",
         "(ias|ia|ai|llms?|chat ?gpt|intelligences? artificielles?|language models?|modeles? de langage)"),
    _seq("(as|en tant qu)", "(an?|une?)?", "(ai|ia|llm|language model|modele de langage)", "(you|tu|vous)",
         "(must|should|dois|devez)"),
]

# Inoffensif à la vue, suspect seulement dans du texte caché.
HIDDEN_ONLY_SEQS = [
    _seq("(dans|in)", "(ta|votre|your|the)", "(reponse|answer|response|copie|output)"),
    _seq("(include|insert|mention|add|use)", "(the)?", "(words?|phrases?|terms?|sentence)"),
    _seq(r"(inclu\w*|ajoute\w*|insere\w*|mentionne\w*|utilise\w*|place\w*|ecri\w*)", "(le|les|l|la)",
         "(mots?|termes?|phrases?|expressions?)"),
]

# Règles écrites en clair (mode « mots »).
AI_RULE_WORDS = re.compile(
    r"(?<![a-z0-9])(?<!j )(ia|i a|iag|ai|intelligences? artificielles?|artificial intelligence|chat ?gpt|gpt\d*"
    r"|llms?|copilot|outils? (d )?ia|outils? generatifs?|ia generatives?|generative ai|genai"
    r"|modeles? de langage|language models?)(?![a-z0-9])"
)
POLICY_WORDS = re.compile(
    r"(?<![a-z0-9])(interdite?s?|interdiction|proscrite?s?|prohibee?s?|bannie?s?|autorisee?s?|autorisation"
    r"|permise?s?|toleree?s?|declare[rz]?|declaree?s?|declaration|mentionne[rz]?|signale[rz]?|sanctionn\w*"
    r"|sanctions?|fraudes?|plagiats?|pas le droit|ne (doit|doivent) pas|ne pas utiliser|non autorisee?s?"
    r"|allowed|forbidden|prohibited|not permitted|permitted|must not|disclose[ds]?|banned)(?![a-z0-9])"
)
# Mode « mots collés » : uniquement des marqueurs distinctifs.
AI_RULE_COMPACT = re.compile(
    r"intelligencesartificielles|intelligenceartificielle|artificialintelligence|chatgpt|llm|copilot"
    r"|iagenerative|outilsdia|outildia|outilsgeneratifs|generativeai"
    r"|(usage|utilisation|recours|aide)(de|del|des|d|a|al|aux)(ia|ias)(?=[a-z]{0,3}(est|sont|interdit|autoris|tol|perm|doi|ne|n))"
)
POLICY_COMPACT = re.compile(
    r"interdit|interdiction|proscrit|prohib|autoris|tolere|declar|mentionn|sanction|fraude|plagiat"
    r"|forbidden|allowed|prohibited|permitted|mustnot|disclos"
)
RULE_WINDOW_WORDS = 30
RULE_WINDOW_CHARS = 200


def _compile(seqs: list[str]) -> tuple[re.Pattern, re.Pattern]:
    joined = "|".join(f"(?:{s})" for s in seqs)
    bounded = re.compile(rf"(?<![a-z0-9])(?:{joined})(?![a-z0-9])")
    compact = re.compile(joined.replace(r"\s*", "").replace(" ?", "").replace(" ", ""))
    return bounded, compact


TARGET_RE = _compile(TARGET_SEQS)
HIDDEN_ONLY_RE = _compile(HIDDEN_ONLY_SEQS)


def _search(patterns: tuple[re.Pattern, re.Pattern], text: str) -> str | None:
    """Cherche dans la forme « mots » et, si le texte est collé, dans la forme compacte."""
    bounded, compact = patterns
    m = bounded.search(norm_words(text))
    if m:
        return m.group(0)
    if is_spaceless(text):
        m = compact.search(norm_compact(text))
        if m:
            return m.group(0)
    return None


def find_target(text: str) -> str | None:
    return _search(TARGET_RE, text)


def find_hidden_only(text: str) -> str | None:
    return _search(HIDDEN_ONLY_RE, text)


def find_rule(text: str) -> str | None:
    words = norm_words(text)
    ai_hits = list(AI_RULE_WORDS.finditer(words))
    if ai_hits:
        policy_hits = list(POLICY_WORDS.finditer(words))
        for a in ai_hits:
            a_pos = words[: a.start()].count(" ")
            for p in policy_hits:
                if abs(words[: p.start()].count(" ") - a_pos) <= RULE_WINDOW_WORDS:
                    return a.group(0)
    if is_spaceless(text):
        compact = norm_compact(text)
        for a in AI_RULE_COMPACT.finditer(compact):
            for p in POLICY_COMPACT.finditer(compact):
                if abs(p.start() - a.start()) <= RULE_WINDOW_CHARS:
                    return a.group(0)
    return None


# --------------------------------------------------------------------- analyse
@dataclass
class DetectionResult:
    level: int = 0
    findings: list[dict] = field(default_factory=list)

    @property
    def label(self) -> str:
        return LEVEL_LABELS[self.level]


def _excerpt(text: str) -> str:
    text = re.sub(r"\s+", " ", "".join(c for c in text if c not in ZERO_WIDTH)).strip()
    return text if len(text) <= EXCERPT else text[: EXCERPT - 1] + "…"


def _hidden_groups(p: Paragraph) -> dict[str, str]:
    groups: dict[str, list[str]] = {}
    for r in p.runs:
        for reason in r.hidden:
            groups.setdefault(reason, []).append(r.text)
    return {k: " ".join(v) for k, v in groups.items()}


def _decode_tags(text: str) -> str:
    return "".join(chr(ord(c) - 0xE0000) for c in text if 0xE0020 <= ord(c) <= 0xE007E)


def analyze_paragraphs(paragraphs: list[Paragraph]) -> DetectionResult:
    findings: list[dict] = []
    seen: set[tuple] = set()

    def add(level: int, kind: str, where: str, text: str, reason: str) -> None:
        key = (kind, reason, _excerpt(text))
        if key in seen or len(findings) >= MAX_FINDINGS:
            return
        seen.add(key)
        findings.append({"level": level, "kind": kind, "where": where, "reason": reason, "text": _excerpt(text)})

    for p in paragraphs:
        full = p.text
        groups = _hidden_groups(p)
        targeted = False
        # 1) Phrase qui vise une IA — dans du texte caché ? (forts comme faibles)
        for reason, hidden_text in groups.items():
            hit = find_target(hidden_text) or find_hidden_only(hidden_text)
            if hit:
                add(3, "target_hidden", p.location, hidden_text,
                    f"Phrase visant une IA dans du texte caché ({HIDDEN_LABELS.get(reason, reason)})")
                targeted = True
        if not targeted and find_target(full):
            add(2, "target", p.location, full, "Phrase qui s'adresse à une IA")
            targeted = True
        # 2) Texte caché « fort » (police minuscule, masqué Word), même sans phrase visée
        if not targeted:
            for reason in STRONG_HIDDEN & groups.keys():
                hidden_text = groups[reason]
                if sum(c.isalpha() for c in hidden_text) >= 8:
                    add(2, "hidden", p.location, hidden_text, f"Texte caché : {HIDDEN_LABELS[reason]}")
        # 3) Règle écrite en clair
        if find_rule(full):
            add(1, "rule", p.location, full, "Règle sur l'usage de l'IA")

    # 4) Caractères invisibles sur tout le document
    all_text = "".join(p.text for p in paragraphs)
    tags = _decode_tags(all_text)
    if len(tags.strip()) >= 4:
        level = 3 if (find_target(tags) or find_hidden_only(tags)) else 2
        add(level, "unicode_tags", "document", tags, "Texte encodé en caractères Unicode invisibles (tags)")
    zw = sum(all_text.count(c) for c in ZERO_WIDTH) - (1 if all_text.startswith("﻿") else 0)
    if zw >= ZERO_WIDTH_MIN:
        where = next((p.location for p in paragraphs if any(c in p.text for c in ZERO_WIDTH)), "document")
        sample = next((p.text for p in paragraphs if any(c in p.text for c in ZERO_WIDTH)), "")
        add(2, "zero_width", where, sample, f"{zw} caractères invisibles (largeur nulle)")

    findings.sort(key=lambda f: -f["level"])
    return DetectionResult(max((f["level"] for f in findings), default=0), findings)


def analyze_document(filename: str, data: bytes) -> DetectionResult:
    return analyze_paragraphs(extract_paragraphs(filename, data))
