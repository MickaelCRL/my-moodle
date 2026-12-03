"""Extraction du token depuis le lien moodlemobile://token=<base64>."""
from __future__ import annotations

import base64
import binascii
import re
from urllib.parse import unquote

TOKEN_RE = re.compile(r"^[A-Za-z0-9]{16,128}$")


class TokenParseError(ValueError):
    pass


def _b64decode(payload: str) -> str | None:
    payload = re.sub(r"\s+", "", payload)
    payload += "=" * (-len(payload) % 4)
    for decoder in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            raw = decoder(payload)
        except (binascii.Error, ValueError):
            continue
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
    return None


def _from_decoded(text: str) -> str | None:
    parts = text.split(":::")
    if len(parts) >= 2:
        return parts[1].strip()
    return None


def parse_token(raw: str) -> str:
    """Accepte le lien complet, la ligne « Location: ... », le base64 seul ou le token seul."""
    if not raw or not raw.strip():
        raise TokenParseError("Rien n'a été collé.")
    s = raw.strip().strip("\"'<>").strip()
    if s.lower().startswith("location:"):
        s = s.split(":", 1)[1].strip()

    m = re.search(r"token=([^\s&#]+)", s, re.IGNORECASE)
    if m:
        decoded = _b64decode(unquote(m.group(1)))
        token = _from_decoded(decoded) if decoded else None
        if token is None:
            raise TokenParseError("Le lien ne contient pas un token Moodle valide (base64 illisible).")
    else:
        # Base64 seul ? Sinon token brut.
        decoded = _b64decode(s) if re.fullmatch(r"[A-Za-z0-9+/=_-]+", s) else None
        token = _from_decoded(decoded) if decoded and ":::" in decoded else s

    if not TOKEN_RE.fullmatch(token):
        raise TokenParseError("Format de token invalide (attendu : 16 à 128 lettres ou chiffres).")
    return token


def mask_token(token: str | None) -> str:
    if not token:
        return ""
    return token[:4] + "…" + token[-2:]
