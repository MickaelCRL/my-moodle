from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import AppConfig  # noqa: E402
from app.db import Database, set_setting  # noqa: E402
from app.moodle import TokenExpired, TooLarge  # noqa: E402

TOKEN = "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6"
NOW = 1_796_000_000.0  # 2026-11-30


def module(mid, name, files, modname="resource"):
    return {
        "id": mid, "name": name, "modname": modname, "url": f"https://moodle.myefrei.fr/mod/{modname}/view.php?id={mid}",
        "contents": [
            {"type": "file", "filename": f["name"], "filepath": f.get("path", "/"), "filesize": f.get("size", 1000),
             "timemodified": f.get("tm", 1_790_000_000),
             "fileurl": f"https://moodle.myefrei.fr/webservice/pluginfile.php/1/mod_resource/content/1/{f['name']}",
             "mimetype": "application/pdf"}
            for f in files
        ],
    }


class FakeClient:
    """Faux client Moodle piloté par un dict partagé."""

    def __init__(self, state: dict):
        self.state = state
        self.calls: list[str] = []

    def close(self):
        pass

    def _maybe_fail(self, name):
        self.calls.append(name)
        if self.state.get("expired"):
            raise TokenExpired("invalidtoken", "Invalid token")

    def site_info(self):
        self._maybe_fail("site_info")
        return {"userid": 42, "fullname": "Moi Étudiant"}

    def users_courses(self, userid):
        self._maybe_fail("users_courses")
        return self.state["courses"]

    def course_contents(self, courseid):
        self._maybe_fail("course_contents")
        return self.state["contents"].get(courseid, [])

    def action_events(self, timesortfrom, limit):
        self._maybe_fail("action_events")
        return {"events": self.state.get("events", [])}

    def grade_items(self, courseid, userid):
        self._maybe_fail("grade_items")
        return {"usergrades": [{"gradeitems": self.state.get("grades", {}).get(courseid, [])}]}

    def submission_status(self, assignid):
        self._maybe_fail("submission_status")
        return self.state.get("submission", {}).get(assignid, {})

    def forums(self, courseids):
        self._maybe_fail("forums")
        return [f for f in self.state.get("forums", []) if f["course"] in courseids]

    def forum_discussions(self, forumid, perpage):
        self._maybe_fail("forum_discussions")
        return {"discussions": self.state.get("discussions", {}).get(forumid, [])[:perpage]}

    def download(self, fileurl, dest, max_bytes):
        self._maybe_fail("download")
        data = self.state.get("blobs", {}).get(fileurl.rsplit("/", 1)[-1], b"%PDF-fake")
        if len(data) > max_bytes:
            raise TooLarge(len(data))
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_bytes(data)
        self.state.setdefault("downloads", []).append(fileurl)
        return len(data)

    def fetch_bytes(self, fileurl, max_bytes):
        self._maybe_fail("fetch_bytes")
        self.state.setdefault("fetched", []).append(fileurl)
        return self.state.get("blobs", {}).get(fileurl.rsplit("/", 1)[-1], b"")


@pytest.fixture
def cfg(tmp_path) -> AppConfig:
    c = AppConfig(data_dir=tmp_path / "data", toasts=False, scheduler=False, frontend_dist=tmp_path / "dist")
    c.ensure_dirs()
    return c


@pytest.fixture
def db(cfg) -> Database:
    return Database(cfg.db_path)


@pytest.fixture
def state() -> dict:
    return {
        "courses": [
            {"id": 1, "shortname": "ALG3101-2627", "fullname": "ALG3101-2627 - Algorithmique (Groupe A)"},
            {"id": 2, "shortname": "SPORT-2627", "fullname": "Sport"},
        ],
        "contents": {
            1: [
                {"section": 0, "name": "Généralités", "modules": [module(10, "Plan du cours", [{"name": "plan.pdf"}])]},
                {"section": 1, "name": "TP", "modules": [
                    module(11, "TP 1", [{"name": "TP1.pdf"}]),
                    module(12, "Page", [{"name": "index.html"}], modname="page"),
                ]},
            ],
            2: [],
        },
    }


@pytest.fixture
def logged_in(db):
    with db.connect() as conn:
        set_setting(conn, "token", TOKEN)
        set_setting(conn, "token_status", "ok")
        set_setting(conn, "userid", 42)
    return db
