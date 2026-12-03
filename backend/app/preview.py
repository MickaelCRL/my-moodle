"""Aperçu : type d'affichage et conversion Word/PowerPoint -> PDF par LibreOffice headless."""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
from pathlib import Path

log = logging.getLogger(__name__)

PDF_EXTS = {"pdf"}
IMAGE_EXTS = {"png", "jpg", "jpeg", "gif", "webp", "bmp", "svg"}
TEXT_EXTS = {"txt", "md", "csv", "tsv", "json", "xml", "yaml", "yml", "log", "py", "c", "h", "cpp", "hpp",
             "java", "js", "ts", "html", "css", "sql", "sh", "r", "m", "tex", "ini", "cfg"}
OFFICE_EXTS = {"doc", "docx", "ppt", "pptx", "odt", "odp", "rtf", "xls", "xlsx", "ods"}
TEXT_EXTRACTABLE = {"docx", "pptx"}

_convert_lock = threading.Lock()  # une conversion à la fois


def preview_kind(ext: str) -> str:
    ext = ext.lower()
    if ext in PDF_EXTS:
        return "pdf"
    if ext in IMAGE_EXTS:
        return "image"
    if ext in TEXT_EXTS:
        return "text"
    if ext in OFFICE_EXTS:
        return "office"
    return "none"


def find_soffice() -> str | None:
    found = shutil.which("soffice") or shutil.which("soffice.exe")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")):
        if base:
            cand = Path(base) / "LibreOffice" / "program" / "soffice.exe"
            if cand.exists():
                return str(cand)
    return None


def convert_to_pdf(src: Path, cache_dir: Path, cache_key: str, soffice: str, timeout: int = 180) -> Path:
    """Convertit `src` en PDF ; résultat gardé en cache sous `cache_key`.pdf."""
    out_dir = cache_dir / "previews"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{cache_key}.pdf"
    if target.exists():
        return target
    with _convert_lock:
        if target.exists():
            return target
        work = cache_dir / "convert-work"
        if work.exists():
            shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        tmp_src = work / f"source{src.suffix.lower()}"
        shutil.copyfile(src, tmp_src)
        profile = (cache_dir / "lo-profile").resolve().as_uri()
        cmd = [soffice, f"-env:UserInstallation={profile}", "--headless", "--norestore",
               "--convert-to", "pdf", "--outdir", str(work), str(tmp_src)]
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout, check=False,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        produced = work / "source.pdf"
        if not produced.exists():
            raise RuntimeError("La conversion LibreOffice a échoué.")
        os.replace(produced, target)
        shutil.rmtree(work, ignore_errors=True)
    return target
