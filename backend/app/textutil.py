"""Petits utilitaires texte : repli des accents, tri naturel, HTML -> texte, noms de fichiers."""
from __future__ import annotations

import re
import unicodedata
from html import unescape
from html.parser import HTMLParser


def fold(text: str) -> str:
    """Minuscules sans accents."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.casefold()


def natural_key(text: str) -> list:
    """Clé de tri naturel : 'TP2' avant 'TP10'."""
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"(\d+)", fold(text)) if p != ""]


_BLOCK = {"p", "div", "br", "li", "ul", "ol", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "table", "blockquote", "pre", "hr"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        elif tag == "li":
            self.parts.append("\n• ")
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCK and tag != "li":
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str | None) -> str:
    if not html:
        return ""
    p = _TextExtractor()
    p.feed(html)
    p.close()
    text = unescape("".join(p.parts)).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


_WIN_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def safe_filename(name: str, max_len: int = 120) -> str:
    """Nom utilisable sous Windows (pas de \\ / : * ? " < > |, pas de nom réservé)."""
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*]+', "_", name or "").strip().strip(".")
    name = re.sub(r"\s+", " ", name)
    if not name:
        name = "sans_nom"
    stem = name.split(".")[0].lower()
    if stem in _WIN_RESERVED:
        name = "_" + name
    if len(name) > max_len:
        if "." in name[-10:]:
            base, ext = name.rsplit(".", 1)
            name = base[: max_len - len(ext) - 1].rstrip() + "." + ext
        else:
            name = name[:max_len].rstrip()
    return name


def human_size(n: int | None) -> str:
    if not n:
        return "0 o"
    size = float(n)
    for unit in ("o", "Ko", "Mo", "Go"):
        if size < 1024 or unit == "Go":
            return f"{size:.0f} {unit}" if unit == "o" else f"{size:.1f} {unit}".replace(".", ",")
        size /= 1024
    return f"{n} o"  # pragma: no cover
