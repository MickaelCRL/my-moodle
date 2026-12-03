"""Notifications : enregistrées dans l'appli + toast Windows (best effort)."""
from __future__ import annotations

import base64
import logging
import os
import subprocess
import sys
import time

from .db import Database, get_setting

log = logging.getLogger(__name__)

# Le texte passe par des variables d'environnement : aucune injection possible dans le script.
_TOAST_PS = r"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$n = $t.GetElementsByTagName('text')
$n.Item(0).AppendChild($t.CreateTextNode($env:MM_TITLE)) | Out-Null
$n.Item(1).AppendChild($t.CreateTextNode($env:MM_BODY)) | Out-Null
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($t))
"""


def _encoded_script() -> str:
    return base64.b64encode(_TOAST_PS.encode("utf-16-le")).decode("ascii")


class Notifier:
    def __init__(self, db: Database, toasts_allowed: bool = True, clock=time.time):
        self.db = db
        self.toasts_allowed = toasts_allowed and sys.platform == "win32"
        self.clock = clock

    def add(self, kind: str, title: str, body: str = "", course_id: int | None = None) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO notifications(created, kind, title, body, course_id) VALUES(?,?,?,?,?)",
                (self.clock(), kind, title, body, course_id),
            )
            enabled = get_setting(conn, "windows_notifications", "1") == "1"
        if enabled and self.toasts_allowed:
            self._toast(title, body)

    def _toast(self, title: str, body: str) -> None:
        env = dict(os.environ, MM_TITLE=title[:200], MM_BODY=body[:500])
        try:
            subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
                 "-EncodedCommand", _encoded_script()],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as e:  # pragma: no cover - dépend du système
            log.warning("Toast Windows impossible : %s", e)
