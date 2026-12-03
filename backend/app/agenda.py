"""Agenda iCal facultatif : quels cours ont lieu aujourd'hui ?

La requête vers l'URL iCal ne contient JAMAIS le token Moodle (client HTTP séparé).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Iterable, Mapping

import httpx

from .config import TZ
from .textutil import fold


def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        if raw.startswith((" ", "\t")) and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def _parse_dt(value: str, params: str) -> date | None:
    value = value.strip()
    try:
        if "VALUE=DATE" in params.upper() and len(value) == 8:
            return datetime.strptime(value, "%Y%m%d").date()
        if value.endswith("Z"):
            dt = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            return dt.astimezone(TZ).date()
        return datetime.strptime(value[:15], "%Y%m%dT%H%M%S").date()
    except ValueError:
        return None


def events_on(ics_text: str, day: date) -> list[str]:
    """Résumés (SUMMARY + DESCRIPTION) des événements qui commencent `day`."""
    out: list[str] = []
    current: dict[str, str] | None = None
    for line in _unfold(ics_text):
        if line == "BEGIN:VEVENT":
            current = {}
        elif line == "END:VEVENT":
            if current is not None and current.get("_date") == day.isoformat():
                out.append(f"{current.get('SUMMARY', '')} {current.get('DESCRIPTION', '')}".strip())
            current = None
        elif current is not None and ":" in line:
            head, value = line.split(":", 1)
            name, _, params = head.partition(";")
            name = name.upper()
            if name == "DTSTART":
                d = _parse_dt(value, params)
                current["_date"] = d.isoformat() if d else ""
            elif name in ("SUMMARY", "DESCRIPTION"):
                current[name] = value.replace("\\,", ",").replace("\\n", " ")
    return out


def courses_today(ics_text: str, courses: Iterable[Mapping], day: date) -> set[int]:
    summaries = [fold(s) for s in events_on(ics_text, day)]
    found: set[int] = set()
    for c in courses:
        needles = []
        if c.get("code"):
            needles.append(fold(c["code"]))
        name = fold(c.get("display_name") or "")
        if len(name) >= 4:
            needles.append(name)
        for n in needles:
            pat = re.compile(r"(?<![a-z0-9])" + re.escape(n) + r"(?![a-z0-9])")
            if any(pat.search(s) for s in summaries):
                found.add(c["id"])
                break
    return found


def fetch_ics(url: str, timeout: float = 20.0) -> str:
    if url.lower().startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    if not re.match(r"^https?://", url, re.IGNORECASE):
        raise ValueError("L'URL de l'agenda doit commencer par http(s):// ou webcal://")
    with httpx.Client(timeout=timeout, follow_redirects=True) as http:
        resp = http.get(url)
        resp.raise_for_status()
        return resp.text
