"""Constantes et chemins de l'application."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

MOODLE_HOST = "moodle.myefrei.fr"
MOODLE_BASE = f"https://{MOODLE_HOST}"
WS_URL = f"{MOODLE_BASE}/webservice/rest/server.php"
LAUNCH_URL = (
    f"{MOODLE_BASE}/admin/tool/mobile/launch.php"
    "?service=moodle_mobile_app&passport=12345&urlscheme=moodlemobile"
)
USER_AGENT = "MoodleMobile"

# Le serveur n'écoute QUE sur la boucle locale. Ne pas rendre configurable.
LISTEN_HOST = "127.0.0.1"
DEFAULT_PORT = 8765

TZ = ZoneInfo("Europe/Paris")
SYNC_HOURS = range(8, 23)  # 8 h ... 22 h inclus

MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024
DETECT_MAX_BYTES = 30 * 1024 * 1024
DETECT_PER_SYNC = 20
DETECT_RECENT_DAYS = 120
NEW_BADGE_HOURS = 12
MISSING_PURGE_DAYS = 7
EVENTS_LIMIT = 50
ANNOUNCEMENTS_PER_COURSE = 5

ROOT_DIR = Path(__file__).resolve().parents[2]
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"


@dataclass
class AppConfig:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("MYMOODLE_DATA", ROOT_DIR / "data")))
    port: int = field(default_factory=lambda: int(os.environ.get("MYMOODLE_PORT", DEFAULT_PORT)))
    toasts: bool = True          # notifications Windows (toast) autorisées
    scheduler: bool = field(default_factory=lambda: os.environ.get("MYMOODLE_NO_SCHEDULER") != "1")
    frontend_dist: Path = FRONTEND_DIST

    @property
    def db_path(self) -> Path:
        return self.data_dir / "my-moodle.sqlite3"

    @property
    def files_dir(self) -> Path:
        return self.data_dir / "files"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.files_dir, self.cache_dir):
            d.mkdir(parents=True, exist_ok=True)
