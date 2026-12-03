"""Client de l'API web service Moodle (REST, format JSON)."""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from .config import MOODLE_HOST, USER_AGENT, WS_URL
from .logsafe import register_secret

log = logging.getLogger(__name__)

EXPIRED_CODES = {"invalidtoken", "accessexception"}


class MoodleError(Exception):
    def __init__(self, errorcode: str, message: str):
        super().__init__(f"{errorcode}: {message}")
        self.errorcode = errorcode
        self.message = message


class TokenExpired(MoodleError):
    pass


class UnsafeURL(ValueError):
    pass


class TooLarge(Exception):
    pass


def validate_moodle_url(url: str) -> str:
    """Refuse toute URL qui n'est pas https://moodle.myefrei.fr/..."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as e:
        raise UnsafeURL(f"URL invalide : {e}") from None
    if parts.scheme != "https" or parts.hostname != MOODLE_HOST or parts.username or parts.password:
        raise UnsafeURL("URL refusée : seul https://moodle.myefrei.fr est autorisé.")
    if port not in (None, 443):
        raise UnsafeURL("URL refusée : port inattendu.")
    return url


def with_token(url: str, token: str) -> str:
    parts = urlsplit(validate_moodle_url(url))
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "token"]
    query.append(("token", token))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def flatten_params(params: dict[str, Any], prefix: str = "") -> list[tuple[str, str]]:
    """{'courseids': [1, 2]} -> [('courseids[0]', '1'), ('courseids[1]', '2')]"""
    out: list[tuple[str, str]] = []
    for key, value in params.items():
        name = f"{prefix}[{key}]" if prefix else str(key)
        if isinstance(value, dict):
            out.extend(flatten_params(value, name))
        elif isinstance(value, (list, tuple)):
            out.extend(flatten_params({str(i): v for i, v in enumerate(value)}, name))
        elif isinstance(value, bool):
            out.append((name, "1" if value else "0"))
        elif value is not None:
            out.append((name, str(value)))
    return out


def raise_for_moodle_error(data: Any) -> None:
    if isinstance(data, dict) and ("exception" in data or "errorcode" in data):
        code = str(data.get("errorcode") or data.get("exception") or "inconnu")
        message = str(data.get("message") or code)
        if code in EXPIRED_CODES:
            raise TokenExpired(code, message)
        raise MoodleError(code, message)


class MoodleClient:
    def __init__(self, token: str, transport: httpx.BaseTransport | None = None, timeout: float = 60.0):
        self.token = token
        register_secret(token)
        self._http = httpx.Client(
            transport=transport,
            timeout=timeout,
            headers={"User-Agent": USER_AGENT},
            follow_redirects=False,
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "MoodleClient":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # --- appel générique -------------------------------------------------
    def call(self, wsfunction: str, **params: Any) -> Any:
        data = [
            ("wstoken", self.token),
            ("wsfunction", wsfunction),
            ("moodlewsrestformat", "json"),
            *flatten_params(params),
        ]
        resp = self._http.post(
            WS_URL,
            content=urlencode(data).encode("ascii"),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        resp.raise_for_status()
        try:
            payload = resp.json()
        except ValueError:
            raise MoodleError("badresponse", "Réponse Moodle illisible (pas du JSON).") from None
        raise_for_moodle_error(payload)
        return payload

    # --- fonctions utilisées ----------------------------------------------
    def site_info(self) -> dict:
        return self.call("core_webservice_get_site_info")

    def users_courses(self, userid: int) -> list[dict]:
        return self.call("core_enrol_get_users_courses", userid=userid)

    def course_contents(self, courseid: int) -> list[dict]:
        return self.call("core_course_get_contents", courseid=courseid)

    def action_events(self, timesortfrom: int, limit: int) -> dict:
        return self.call(
            "core_calendar_get_action_events_by_timesort",
            timesortfrom=timesortfrom,
            limitnum=limit,
        )

    def grade_items(self, courseid: int, userid: int) -> dict:
        return self.call("gradereport_user_get_grade_items", courseid=courseid, userid=userid)

    def submission_status(self, assignid: int) -> dict:
        return self.call("mod_assign_get_submission_status", assignid=assignid)

    def forums(self, courseids: list[int]) -> list[dict]:
        return self.call("mod_forum_get_forums_by_courses", courseids=courseids)

    def forum_discussions(self, forumid: int, perpage: int) -> dict:
        return self.call("mod_forum_get_forum_discussions", forumid=forumid, page=0, perpage=perpage)

    # --- fichiers ------------------------------------------------------------
    def _open_stream(self, fileurl: str):
        url = with_token(fileurl, self.token)
        for _ in range(5):
            req = self._http.build_request("GET", url)
            resp = self._http.send(req, stream=True)
            if resp.is_redirect:
                location = resp.headers.get("location", "")
                resp.close()
                # On ne suit une redirection que si elle reste sur moodle.myefrei.fr
                url = validate_moodle_url(str(httpx.URL(url).join(location)))
                continue
            return resp
        raise MoodleError("toomanyredirects", "Trop de redirections.")

    def _check_response(self, resp: httpx.Response, max_bytes: int) -> None:
        if resp.status_code >= 400:
            raise httpx.HTTPStatusError(f"HTTP {resp.status_code}", request=resp.request, response=resp)
        ctype = resp.headers.get("content-type", "")
        if "application/json" in ctype:
            resp.read()
            raise_for_moodle_error(resp.json())
        length = resp.headers.get("content-length")
        if length and length.isdigit() and int(length) > max_bytes:
            raise TooLarge(int(length))

    def download(self, fileurl: str, dest: Path, max_bytes: int) -> int:
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        resp = self._open_stream(fileurl)
        size = 0
        try:
            self._check_response(resp, max_bytes)
            with open(tmp, "wb") as fh:
                for chunk in resp.iter_bytes(1 << 16):
                    size += len(chunk)
                    if size > max_bytes:
                        raise TooLarge(size)
                    fh.write(chunk)
            os.replace(tmp, dest)
        finally:
            resp.close()
            if tmp.exists():
                tmp.unlink(missing_ok=True)
        return size

    def fetch_bytes(self, fileurl: str, max_bytes: int) -> bytes:
        resp = self._open_stream(fileurl)
        try:
            self._check_response(resp, max_bytes)
            buf = bytearray()
            for chunk in resp.iter_bytes(1 << 16):
                buf.extend(chunk)
                if len(buf) > max_bytes:
                    raise TooLarge(len(buf))
            return bytes(buf)
        finally:
            resp.close()
