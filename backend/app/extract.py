"""Extraction de texte PDF / DOCX / PPTX, paragraphe par paragraphe, avec repérage du texte caché.

Marqueurs de texte caché (Run.hidden) :
  forts  : "tiny" (police minuscule), "vanish" (texte masqué Word)
  faibles: "white" (blanc), "offpage" (hors page), "invisible" (rendu invisible / opacité 0),
           "hidden_slide" (diapositive masquée)
Les marqueurs faibles seuls ne déclenchent pas d'alerte (titres blancs sur fond coloré, OCR…).
"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

STRONG_HIDDEN = {"tiny", "vanish"}
HIDDEN_LABELS = {
    "tiny": "police minuscule",
    "vanish": "texte masqué Word",
    "white": "texte blanc",
    "offpage": "hors de la page",
    "invisible": "texte invisible",
    "hidden_slide": "diapositive masquée",
}
TINY_PT = 2.5
MAX_XML_BYTES = 80 * 1024 * 1024  # garde-fou contre les archives piégées


@dataclass
class Run:
    text: str
    hidden: frozenset[str] = frozenset()


@dataclass
class Paragraph:
    location: str
    runs: list[Run] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "".join(r.text for r in self.runs)


class UnsupportedFormat(ValueError):
    pass


# --------------------------------------------------------------------- PDF
def _is_white(color: int | None) -> bool:
    if color is None:
        return False
    r, g, b = (color >> 16) & 255, (color >> 8) & 255, color & 255
    return min(r, g, b) >= 0xF0


def pdf_paragraphs(data: bytes) -> list[Paragraph]:
    import pymupdf

    paras: list[Paragraph] = []
    flags = (pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_MEDIABOX_CLIP & ~pymupdf.TEXT_PRESERVE_IMAGES)
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        for pno, page in enumerate(doc, start=1):
            rect = page.rect
            # clip infini : sinon MuPDF ignore le texte placé hors de la page
            d = page.get_text("dict", flags=flags, clip=pymupdf.INFINITE_RECT())
            for block in d.get("blocks", []):
                if block.get("type") != 0:
                    continue
                para = Paragraph(location=f"page {pno}")
                for li, line in enumerate(block.get("lines", [])):
                    if li:
                        para.runs.append(Run(" "))
                    for span in line.get("spans", []):
                        text = span.get("text", "")
                        if not text:
                            continue
                        hidden = set()
                        size = span.get("size") or 0
                        if 0 < size < TINY_PT:
                            hidden.add("tiny")
                        if _is_white(span.get("color")):
                            hidden.add("white")
                        x0, y0, x1, y1 = span.get("bbox", (0, 0, 0, 0))
                        if x1 <= rect.x0 or x0 >= rect.x1 or y1 <= rect.y0 or y0 >= rect.y1:
                            hidden.add("offpage")
                        if span.get("alpha", 255) == 0:
                            hidden.add("invisible")
                        para.runs.append(Run(text, frozenset(hidden)))
                if para.text.strip():
                    paras.append(para)
            # Texte en mode de rendu invisible (3) ou opacité nulle : souvent une couche OCR.
            try:
                chars = [
                    "".join(chr(c[0]) for c in tr.get("chars", []))
                    for tr in page.get_texttrace()
                    if tr.get("type") == 3 or tr.get("opacity", 1) == 0
                ]
            except Exception:  # pragma: no cover - selon les PDF
                chars = []
            invisible = " ".join(c for c in chars if c.strip())
            if invisible.strip():
                paras.append(Paragraph(f"page {pno}", [Run(invisible, frozenset({"invisible"}))]))
    return paras


# --------------------------------------------------------------------- ZIP utils
def _read_xml(zf: zipfile.ZipFile, name: str) -> ET.Element | None:
    try:
        info = zf.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_XML_BYTES:
        raise UnsupportedFormat("Fichier XML interne trop gros.")
    return ET.fromstring(zf.read(name))


def _natural_parts(zf: zipfile.ZipFile, pattern: str) -> list[tuple[int, str]]:
    out = []
    for n in zf.namelist():
        m = re.fullmatch(pattern, n)
        if m:
            out.append((int(m.group(1)), n))
    return sorted(out)


# --------------------------------------------------------------------- DOCX
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_OFF = {"0", "false", "off"}


def _on(el: ET.Element | None) -> bool:
    return el is not None and el.get(f"{W}val", "1").lower() not in _OFF


def _rpr_flags(rpr: ET.Element | None) -> set[str]:
    flags: set[str] = set()
    if rpr is None:
        return flags
    if _on(rpr.find(f"{W}vanish")) or _on(rpr.find(f"{W}specVanish")):
        flags.add("vanish")
    sz = rpr.find(f"{W}sz")
    if sz is not None:
        try:
            if int(sz.get(f"{W}val", "24")) < TINY_PT * 2:
                flags.add("tiny")
        except ValueError:
            pass
    color = rpr.find(f"{W}color")
    if color is not None and color.get(f"{W}val", "").upper() == "FFFFFF":
        flags.add("white")
    return flags


def _docx_style_flags(zf: zipfile.ZipFile) -> dict[str, set[str]]:
    root = _read_xml(zf, "word/styles.xml")
    out: dict[str, set[str]] = {}
    if root is None:
        return out
    for st in root.iter(f"{W}style"):
        flags = _rpr_flags(st.find(f"{W}rPr"))
        if flags:
            out[st.get(f"{W}styleId", "")] = flags
    return out


def _docx_part(root: ET.Element, label: str, styles: dict[str, set[str]]) -> list[Paragraph]:
    paras: list[Paragraph] = []
    counter = [0]

    def walk(el: ET.Element, cur: Paragraph | None, pflags: set[str]) -> None:
        tag = el.tag
        if tag == f"{W}p":
            counter[0] += 1
            para = Paragraph(location=f"{label} §{counter[0]}")
            ppr = el.find(f"{W}pPr")
            new_flags = set()
            if ppr is not None:
                ps = ppr.find(f"{W}pStyle")
                if ps is not None:
                    new_flags |= styles.get(ps.get(f"{W}val", ""), set())
            paras.append(para)
            for ch in el:
                if ch.tag != f"{W}pPr":
                    walk(ch, para, new_flags)
            return
        if tag == f"{W}r" and cur is not None:
            rpr = el.find(f"{W}rPr")
            flags = set(pflags) | _rpr_flags(rpr)
            if rpr is not None:
                rs = rpr.find(f"{W}rStyle")
                if rs is not None:
                    flags |= styles.get(rs.get(f"{W}val", ""), set())
            parts: list[str] = []
            for ch in el:
                if ch.tag == f"{W}t":
                    parts.append(ch.text or "")
                elif ch.tag in (f"{W}tab", f"{W}br", f"{W}cr"):
                    parts.append(" ")
                elif ch.tag != f"{W}rPr":
                    walk(ch, cur, pflags)  # zones de texte imbriquées
            if parts:
                cur.runs.append(Run("".join(parts), frozenset(flags)))
            return
        for ch in el:
            walk(ch, cur, pflags)

    walk(root, None, set())
    return [p for p in paras if p.text.strip()]


def docx_paragraphs(data: bytes) -> list[Paragraph]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise UnsupportedFormat("DOCX illisible") from e
    with zf:
        styles = _docx_style_flags(zf)
        paras: list[Paragraph] = []
        root = _read_xml(zf, "word/document.xml")
        if root is None:
            raise UnsupportedFormat("DOCX sans document.xml")
        paras += _docx_part(root, "texte", styles)
        for prefix, label in (("header", "en-tête"), ("footer", "pied de page")):
            for _, name in _natural_parts(zf, rf"word/{prefix}(\d+)\.xml"):
                part = _read_xml(zf, name)
                if part is not None:
                    paras += _docx_part(part, label, styles)
        for name, label in (("word/footnotes.xml", "note de bas de page"), ("word/endnotes.xml", "note de fin"),
                            ("word/comments.xml", "commentaire")):
            part = _read_xml(zf, name)
            if part is not None:
                paras += _docx_part(part, label, styles)
    return paras


# --------------------------------------------------------------------- PPTX
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"


def _pptx_run_flags(rpr: ET.Element | None) -> set[str]:
    flags: set[str] = set()
    if rpr is None:
        return flags
    sz = rpr.get("sz")
    if sz and sz.isdigit() and int(sz) < TINY_PT * 100:
        flags.add("tiny")
    fill = rpr.find(f"{A}solidFill")
    if fill is not None:
        srgb = fill.find(f"{A}srgbClr")
        scheme = fill.find(f"{A}schemeClr")
        if (srgb is not None and srgb.get("val", "").upper() == "FFFFFF") or (
            scheme is not None and scheme.get("val") in ("bg1", "lt1")
        ):
            flags.add("white")
    return flags


def _offslide(shape: ET.Element, width: int, height: int) -> bool:
    xfrm = None
    for path in (f"{P}spPr/{A}xfrm", f"{P}xfrm"):
        xfrm = shape.find(path)
        if xfrm is not None:
            break
    if xfrm is None or not width or not height:
        return False
    off, ext = xfrm.find(f"{A}off"), xfrm.find(f"{A}ext")
    if off is None:
        return False
    try:
        x, y = int(off.get("x", 0)), int(off.get("y", 0))
        cx = int(ext.get("cx", 0)) if ext is not None else 0
        cy = int(ext.get("cy", 0)) if ext is not None else 0
    except ValueError:
        return False
    return x >= width or y >= height or x + cx <= 0 or y + cy <= 0


def _pptx_part(root: ET.Element, label: str, base_flags: set[str], width: int, height: int) -> list[Paragraph]:
    paras: list[Paragraph] = []

    def walk(el: ET.Element, flags: set[str], top: bool) -> None:
        if el.tag in (f"{P}sp", f"{P}graphicFrame", f"{P}cxnSp"):
            local = set(flags)
            if top and _offslide(el, width, height):
                local.add("offpage")
            for ch in el:
                walk(ch, local, False)
            return
        if el.tag == f"{P}grpSp":
            for ch in el:
                walk(ch, flags, False)  # coordonnées de groupe : pas de test hors page
            return
        if el.tag == f"{A}p":
            para = Paragraph(location=label)
            for r in el:
                if r.tag in (f"{A}r", f"{A}fld"):
                    t = r.find(f"{A}t")
                    if t is not None and t.text:
                        para.runs.append(Run(t.text, frozenset(flags | _pptx_run_flags(r.find(f"{A}rPr")))))
                elif r.tag == f"{A}br":
                    para.runs.append(Run(" "))
            if para.text.strip():
                paras.append(para)
            return
        for ch in el:
            walk(ch, flags, top or el.tag == f"{P}spTree")

    walk(root, set(base_flags), False)
    return paras


def pptx_paragraphs(data: bytes) -> list[Paragraph]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise UnsupportedFormat("PPTX illisible") from e
    with zf:
        width = height = 0
        pres = _read_xml(zf, "ppt/presentation.xml")
        if pres is not None:
            sz = pres.find(f"{P}sldSz")
            if sz is not None:
                width, height = int(sz.get("cx", 0)), int(sz.get("cy", 0))
        paras: list[Paragraph] = []
        for num, name in _natural_parts(zf, r"ppt/slides/slide(\d+)\.xml"):
            root = _read_xml(zf, name)
            if root is None:
                continue
            base = {"hidden_slide"} if root.get("show") == "0" else set()
            paras += _pptx_part(root, f"diapo {num}", base, width, height)
        for num, name in _natural_parts(zf, r"ppt/notesSlides/notesSlide(\d+)\.xml"):
            root = _read_xml(zf, name)
            if root is not None:
                paras += _pptx_part(root, f"notes {num}", set(), 0, 0)
    return paras


# --------------------------------------------------------------------- API
def extract_paragraphs(filename: str, data: bytes) -> list[Paragraph]:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext == "pdf":
        return pdf_paragraphs(data)
    if ext == "docx":
        return docx_paragraphs(data)
    if ext == "pptx":
        return pptx_paragraphs(data)
    raise UnsupportedFormat(f"Format non pris en charge : .{ext}")


def extract_text(filename: str, data: bytes) -> str:
    """Texte brut pour l'aperçu (sans le texte caché)."""
    lines = []
    last_loc = None
    for p in extract_paragraphs(filename, data):
        visible = "".join(r.text for r in p.runs if not r.hidden).strip()
        if not visible:
            continue
        if p.location.split(" §")[0] != last_loc and last_loc is not None and not p.location.startswith("texte"):
            lines.append("")
        last_loc = p.location.split(" §")[0]
        lines.append(visible)
    return "\n".join(lines)
