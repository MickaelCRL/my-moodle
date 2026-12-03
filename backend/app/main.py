"""API FastAPI + service du front buildé."""
from __future__ import annotations

import json
import logging
import mimetypes
import threading
import time
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel

from . import config as C
from .agenda import courses_today, fetch_ics
from .courses import course_group
from .db import Database, get_setting, set_setting
from .detector import LEVEL_LABELS
from .extract import extract_text
from .filetypes import CATEGORY_LABELS, extension, guess_category
from .filters import (KIND_LABELS, KINDS, course_ignore_reason, file_ignore_reason, normalize_rule_value,
                      rules_from_rows)
from .logsafe import forget_secret, register_secret, setup_logging
from .moodle import MoodleClient, MoodleError, TokenExpired, TooLarge
from .notify import Notifier
from .preview import TEXT_EXTRACTABLE, convert_to_pdf, find_soffice, preview_kind
from .scheduler import HourlyScheduler, in_sync_window
from .sync import SyncEngine, mark_token_expired
from .token_parse import TokenParseError, mask_token, parse_token

log = logging.getLogger(__name__)

# Sous Windows, la table MIME vient du registre et sert parfois .js/.mjs en text/plain,
# ce que les navigateurs refusent pour les modules (worker pdf.js).
for _ext, _type in ((".js", "text/javascript"), (".mjs", "text/javascript"), (".css", "text/css"),
                    (".svg", "image/svg+xml"), (".wasm", "application/wasm"), (".json", "application/json")):
    mimetypes.add_type(_type, _ext)

CSRF_HEADER = "x-app"
CSRF_VALUE = "my-moodle"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
PAGE_CSP = ("default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; worker-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'")
FILE_CSP = "sandbox; default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'"


class TokenIn(BaseModel):
    value: str


class CoursePatch(BaseModel):
    auto_download: bool | None = None
    ignored: bool | None = None


class DonePatch(BaseModel):
    done: bool


class RuleIn(BaseModel):
    kind: str
    value: str
    course_id: int | None = None
    label: str | None = None


class IgnoreIn(BaseModel):
    ignored: bool = True


class SettingsIn(BaseModel):
    ics_url: str | None = None
    windows_notifications: bool | None = None


class ReadIn(BaseModel):
    ids: list[int] | None = None


def create_app(
    cfg: C.AppConfig | None = None,
    client_factory: Callable[[str], MoodleClient] = MoodleClient,
    clock: Callable[[], float] = time.time,
) -> FastAPI:
    cfg = cfg or C.AppConfig()
    cfg.ensure_dirs()
    db = Database(cfg.db_path)
    notifier = Notifier(db, cfg.toasts, clock)
    engine = SyncEngine(db, cfg, notifier, client_factory, clock)
    scheduler = HourlyScheduler(engine.run)
    soffice = find_soffice()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        with db.connect() as conn:
            register_secret(get_setting(conn, "token"))
            last = float(get_setting(conn, "last_sync", "0") or 0)
            ready = get_setting(conn, "token") and get_setting(conn, "token_status") != "expired"
        if cfg.scheduler:
            scheduler.start()
            if ready and in_sync_window(datetime.now(C.TZ)) and clock() - last > 3600:
                threading.Thread(target=engine.run, args=("démarrage",), daemon=True).start()
        yield
        scheduler.stop()

    app = FastAPI(title="Mon Moodle", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.db, app.state.engine, app.state.cfg = db, engine, cfg
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.url.path.startswith("/api/") and request.method not in SAFE_METHODS:
            if request.headers.get(CSRF_HEADER) != CSRF_VALUE:
                return JSONResponse({"detail": "En-tête X-App manquant."}, status_code=403)
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if not request.url.path.startswith("/api/"):
            response.headers.setdefault("Content-Security-Policy", PAGE_CSP)
        return response

    # ------------------------------------------------------------ helpers
    def now() -> float:
        return clock()

    def today() -> date:
        return datetime.fromtimestamp(now(), C.TZ).date()

    def rules(conn):
        return rules_from_rows(conn.execute("SELECT * FROM rules").fetchall())

    def is_new(row) -> bool:
        return not row["initial"] and (now() - (row["first_seen"] or 0)) < C.NEW_BADGE_HOURS * 3600

    def client() -> MoodleClient:
        with db.connect() as conn:
            token = get_setting(conn, "token")
            status = get_setting(conn, "token_status")
        if not token:
            raise HTTPException(409, "Pas de token Moodle : connecte-toi dans Réglages.")
        if status == "expired":
            raise HTTPException(409, "Token Moodle expiré : recolle un nouveau token.")
        return client_factory(token)

    def file_json(row, rule_list, detection=None) -> dict:
        d = dict(row)
        ext = extension(d["filename"])
        cat = guess_category(d["filename"], d.get("module_name"))
        out = {
            "id": d["id"], "course_id": d["course_id"], "filename": d["filename"], "ext": ext,
            "section_num": d["section_num"], "section_name": d["section_name"],
            "module_name": d["module_name"], "module_url": d["module_url"],
            "filesize": d["filesize"], "timemodified": d["timemodified"], "mimetype": d["mimetype"],
            "category": cat, "category_label": CATEGORY_LABELS[cat],
            "is_new": is_new(row), "missing": d["missing_since"] is not None, "missing_since": d["missing_since"],
            "downloaded": d["local_path"] is not None,
            "outdated": d["local_path"] is not None and (d["timemodified"] or 0) > (d["downloaded_timemodified"] or 0),
            "too_big": (d["filesize"] or 0) > C.MAX_DOWNLOAD_BYTES,
            "ignored_reason": file_ignore_reason(d, rule_list),
            "manually_ignored": any(r.kind == "file" and r.value == d["key"] for r in rule_list),
            "preview": preview_kind(ext),
            "download_error": d["download_error"],
            "detection": None,
        }
        if detection is not None and detection["error"] is None:
            out["detection"] = {
                "level": detection["level"], "label": LEVEL_LABELS[detection["level"]],
                "findings": json.loads(detection["findings"] or "[]"), "analyzed_at": detection["analyzed_at"],
            }
        return out

    def agenda_today(courses: list[dict]) -> set[int]:
        with db.connect() as conn:
            url = get_setting(conn, "ics_url")
        if not url:
            return set()
        cache = cfg.cache_dir / "agenda.ics"
        try:
            if not cache.exists() or now() - cache.stat().st_mtime > 6 * 3600:
                cache.write_text(fetch_ics(url, timeout=10), encoding="utf-8")
        except (httpx.HTTPError, ValueError, OSError) as e:
            log.info("Agenda indisponible : %s", type(e).__name__)
        if not cache.exists():
            return set()
        return courses_today(cache.read_text(encoding="utf-8"), courses, today())

    # ------------------------------------------------------------ statut & token
    @app.get("/api/status")
    def status() -> dict:
        with db.connect() as conn:
            token = get_setting(conn, "token")
            last_result = get_setting(conn, "last_sync_result")
            unread = conn.execute("SELECT COUNT(*) FROM notifications WHERE read=0").fetchone()[0]
            data = {
                "connected": bool(token),
                "token_status": get_setting(conn, "token_status") if token else None,
                "token_hint": mask_token(token),
                "user": {"fullname": get_setting(conn, "fullname"), "userid": get_setting(conn, "userid")},
                "last_sync": float(get_setting(conn, "last_sync", "0") or 0) or None,
                "last_result": json.loads(last_result) if last_result else None,
                "settings": {
                    "ics_url": get_setting(conn, "ics_url") or "",
                    "windows_notifications": get_setting(conn, "windows_notifications", "1") == "1",
                },
                "unread_notifications": unread,
            }
        data.update(
            syncing=engine.running, phase=engine.phase,
            next_sync=scheduler.next_run.timestamp() if scheduler.next_run else None,
            soffice=bool(soffice), launch_url=C.LAUNCH_URL, now=now(),
        )
        return data

    @app.post("/api/token")
    def set_token(body: TokenIn) -> dict:
        try:
            token = parse_token(body.value)
        except TokenParseError as e:
            raise HTTPException(400, str(e)) from None
        c = client_factory(token)
        try:
            info = c.site_info()
        except TokenExpired:
            raise HTTPException(400, "Moodle refuse ce token (invalide ou expiré).") from None
        except MoodleError as e:
            raise HTTPException(400, f"Erreur Moodle : {e.message}") from None
        except httpx.HTTPError:
            raise HTTPException(502, "Moodle injoignable. Vérifie ta connexion.") from None
        finally:
            c.close()
        if not info.get("userid"):
            raise HTTPException(400, "Réponse Moodle inattendue (pas d'userid).")
        with db.connect() as conn:
            old = get_setting(conn, "token")
            set_setting(conn, "token", token)
            set_setting(conn, "token_status", "ok")
            set_setting(conn, "userid", int(info["userid"]))
            set_setting(conn, "fullname", info.get("fullname") or "")
        if old and old != token:
            forget_secret(old)
        register_secret(token)
        threading.Thread(target=engine.run, args=("connexion",), daemon=True).start()
        return {"ok": True, "fullname": info.get("fullname"), "userid": info["userid"]}

    @app.delete("/api/token")
    def delete_token() -> dict:
        with db.connect() as conn:
            forget_secret(get_setting(conn, "token"))
            for k in ("token", "token_status", "userid", "fullname"):
                set_setting(conn, k, None)
        return {"ok": True}

    @app.post("/api/sync")
    def start_sync() -> dict:
        if engine.running:
            return {"started": False, "message": "Synchro déjà en cours."}
        with db.connect() as conn:
            if not get_setting(conn, "token"):
                raise HTTPException(409, "Pas de token Moodle : connecte-toi dans Réglages.")
            if get_setting(conn, "token_status") == "expired":
                raise HTTPException(409, "Token Moodle expiré : recolle un nouveau token.")
        threading.Thread(target=engine.run, args=("manuel",), daemon=True).start()
        return {"started": True}

    # ------------------------------------------------------------ cours
    @app.get("/api/courses")
    def list_courses() -> dict:
        t = today()
        with db.connect() as conn:
            rule_list = rules(conn)
            rows = [dict(r) for r in conn.execute("SELECT * FROM courses WHERE enrolled=1").fetchall()]
            stats = {
                r["course_id"]: dict(r) for r in conn.execute(
                    "SELECT course_id, COUNT(*) AS n,"
                    " SUM(CASE WHEN initial=0 AND first_seen > ? THEN 1 ELSE 0 END) AS n_new"
                    " FROM files WHERE missing_since IS NULL GROUP BY course_id",
                    (now() - C.NEW_BADGE_HOURS * 3600,),
                ).fetchall()
            }
            levels = {
                r["course_id"]: r["lvl"] for r in conn.execute(
                    "SELECT f.course_id, MAX(d.level) AS lvl FROM detections d JOIN files f ON f.id=d.file_id"
                    " WHERE f.missing_since IS NULL GROUP BY f.course_id"
                ).fetchall()
            }
            deadlines = {
                r["course_id"]: r["n"] for r in conn.execute(
                    "SELECT course_id, COUNT(*) AS n FROM events WHERE timesort >= ? AND id NOT IN"
                    " (SELECT id FROM events_done) GROUP BY course_id", (now(),),
                ).fetchall()
            }
        today_ids = agenda_today(rows)
        groups: dict[str, dict] = {}
        ignored: list[dict] = []
        for r in rows:
            reason = course_ignore_reason(r, rule_list)
            g = course_group(r["semester"], r["year_start"], t)
            st = stats.get(r["id"], {})
            item = {
                "id": r["id"], "display_name": r["display_name"], "shortname": r["shortname"],
                "fullname": r["fullname"], "code": r["code"], "semester": r["semester"],
                "auto_download": bool(r["auto_download"]), "ignored_reason": reason,
                "is_new": is_new(r), "today": r["id"] in today_ids,
                "files": st.get("n", 0), "new_files": st.get("n_new", 0) or 0,
                "ai_level": levels.get(r["id"], 0) or 0, "deadlines": deadlines.get(r["id"], 0),
                "group": g.label,
            }
            if reason:
                ignored.append(item)
            else:
                groups.setdefault(g.key, {"key": g.key, "label": g.label, "order": list(g.order), "courses": []})
                groups[g.key]["courses"].append(item)
        ordered = sorted(groups.values(), key=lambda x: x["order"])
        return {"groups": ordered, "ignored": ignored, "agenda": bool(today_ids)}

    def course_row(conn, course_id: int):
        row = conn.execute("SELECT * FROM courses WHERE id=?", (course_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Cours inconnu.")
        return row

    @app.get("/api/courses/{course_id}")
    def course_detail(course_id: int) -> dict:
        with db.connect() as conn:
            c = dict(course_row(conn, course_id))
            rule_list = rules(conn)
            dets = {r["file_id"]: r for r in conn.execute(
                "SELECT d.* FROM detections d JOIN files f ON f.id=d.file_id WHERE f.course_id=?", (course_id,)
            ).fetchall()}
            files = [file_json(r, rule_list, dets.get(r["id"])) for r in conn.execute(
                "SELECT * FROM files WHERE course_id=?", (course_id,)
            ).fetchall()]
            done = {r["id"] for r in conn.execute("SELECT id FROM events_done").fetchall()}
            events = [dict(r, done=r["id"] in done) for r in conn.execute(
                "SELECT * FROM events WHERE course_id=? AND timesort >= ? ORDER BY timesort", (course_id, now())
            ).fetchall()]
            grades = [dict(r) for r in conn.execute(
                "SELECT * FROM grades WHERE course_id=? ORDER BY sortorder", (course_id,)
            ).fetchall()]
            anns = [dict(r, is_new=is_new(r)) for r in conn.execute(
                "SELECT * FROM announcements WHERE course_id=? ORDER BY created DESC LIMIT ?",
                (course_id, C.ANNOUNCEMENTS_PER_COURSE),
            ).fetchall()]
            course_rules = [dict(r) for r in conn.execute(
                "SELECT * FROM rules WHERE course_id=? AND kind<>'file'", (course_id,)
            ).fetchall()]
        visible = [f for f in files if not f["missing"] and not f["ignored_reason"]]
        ignored = [f for f in files if not f["missing"] and f["ignored_reason"]]
        missing = [f for f in files if f["missing"]]
        ai = [
            {"file_id": f["id"], "filename": f["filename"], **f["detection"]}
            for f in files if f["detection"] and f["detection"]["level"] > 0 and not f["missing"]
        ]
        ai.sort(key=lambda x: -x["level"])
        return {
            "course": {
                "id": c["id"], "display_name": c["display_name"], "shortname": c["shortname"],
                "fullname": c["fullname"], "code": c["code"], "auto_download": bool(c["auto_download"]),
                "ignored_reason": course_ignore_reason(c, rule_list), "is_new": is_new(c),
                "url": f"{C.MOODLE_BASE}/course/view.php?id={c['id']}",
            },
            "files": visible, "ignored_files": ignored, "missing_files": missing,
            "events": events, "grades": grades, "announcements": anns, "ai": ai, "rules": course_rules,
        }

    def set_rule(conn, kind: str, value: str, course_id: int | None, on: bool, label: str | None = None) -> None:
        conn.execute("DELETE FROM rules WHERE kind=? AND value=? AND course_id IS ?", (kind, value, course_id))
        if on:
            conn.execute("INSERT INTO rules(kind, value, course_id, label, created) VALUES(?,?,?,?,?)",
                         (kind, value, course_id, label, now()))

    @app.patch("/api/courses/{course_id}")
    def patch_course(course_id: int, body: CoursePatch) -> dict:
        with db.connect() as conn:
            c = course_row(conn, course_id)
            if body.auto_download is not None:
                conn.execute("UPDATE courses SET auto_download=? WHERE id=?", (int(body.auto_download), course_id))
            if body.ignored is not None:
                set_rule(conn, "course", str(course_id), None, body.ignored, c["display_name"])
        return {"ok": True}

    # ------------------------------------------------------------ échéances
    @app.get("/api/deadlines")
    def deadlines() -> list[dict]:
        with db.connect() as conn:
            done = {r["id"] for r in conn.execute("SELECT id FROM events_done").fetchall()}
            rows = conn.execute(
                "SELECT e.*, c.display_name AS course_name FROM events e LEFT JOIN courses c ON c.id=e.course_id"
                " WHERE e.timesort >= ? ORDER BY e.timesort", (now(),),
            ).fetchall()
        return [dict(r, done=r["id"] in done) for r in rows]

    @app.patch("/api/deadlines/{event_id}")
    def mark_done(event_id: int, body: DonePatch) -> dict:
        with db.connect() as conn:
            if conn.execute("SELECT 1 FROM events WHERE id=?", (event_id,)).fetchone() is None:
                raise HTTPException(404, "Échéance inconnue.")
            if body.done:
                conn.execute("INSERT OR REPLACE INTO events_done(id, done_at) VALUES(?,?)", (event_id, now()))
            else:
                conn.execute("DELETE FROM events_done WHERE id=?", (event_id,))
        return {"ok": True}

    # ------------------------------------------------------------ fichiers
    def file_row(conn, file_id: int):
        row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Fichier inconnu.")
        return row

    def ensure_local(file_id: int) -> Path:
        with db.connect() as conn:
            row = file_row(conn, file_id)
        fresh = row["local_path"] and (row["downloaded_timemodified"] or 0) >= (row["timemodified"] or 0)
        if fresh:
            path = engine.absolute(row["local_path"])
            if path.exists():
                return path
        if row["missing_since"] is not None and row["local_path"]:
            path = engine.absolute(row["local_path"])
            if path.exists():
                return path
        if row["missing_since"] is not None:
            raise HTTPException(410, "Ce fichier n'est plus disponible sur Moodle.")
        c = client()
        try:
            return engine.download_file(c, file_id)
        except TooLarge:
            raise HTTPException(413, "Fichier trop gros (> 200 Mo) : à récupérer sur Moodle.") from None
        except TokenExpired:
            mark_token_expired(db, notifier)
            raise HTTPException(409, "Token Moodle expiré : recolle un nouveau token.") from None
        except (MoodleError, httpx.HTTPError) as e:
            raise HTTPException(502, f"Téléchargement impossible : {type(e).__name__}") from None
        finally:
            c.close()

    @app.post("/api/files/{file_id}/download")
    def download(file_id: int) -> dict:
        ensure_local(file_id)
        with db.connect() as conn:
            row = file_row(conn, file_id)
            det = conn.execute("SELECT * FROM detections WHERE file_id=?", (file_id,)).fetchone()
            return file_json(row, rules(conn), det)

    @app.get("/api/files/{file_id}/content")
    def content(file_id: int, download: int = 0):
        with db.connect() as conn:
            row = file_row(conn, file_id)
        if not row["local_path"]:
            raise HTTPException(404, "Fichier pas encore téléchargé.")
        path = engine.absolute(row["local_path"])
        if not path.exists():
            raise HTTPException(404, "Fichier absent du disque.")
        ext = extension(row["filename"])
        media = mimetypes.guess_type(row["filename"])[0] or row["mimetype"] or "application/octet-stream"
        if ext in ("html", "htm", "svg", "xml", "xhtml") and not download:
            media = "text/plain; charset=utf-8"
        elif media.startswith("text/"):
            media = media.split(";")[0] + "; charset=utf-8"
        resp = FileResponse(path, media_type=media, filename=row["filename"],
                            content_disposition_type="attachment" if download else "inline")
        resp.headers["Content-Security-Policy"] = FILE_CSP
        return resp

    @app.get("/api/files/{file_id}/preview")
    def preview(file_id: int) -> dict:
        with db.connect() as conn:
            row = file_row(conn, file_id)
        ext = extension(row["filename"])
        kind = preview_kind(ext)
        if kind == "none":
            return {"kind": "none", "message": "Pas d'aperçu pour ce type de fichier."}
        path = ensure_local(file_id)
        if kind in ("pdf", "image", "text"):
            return {"kind": kind, "url": f"/api/files/{file_id}/content"}
        if soffice:
            return {"kind": "pdf", "url": f"/api/files/{file_id}/converted", "converted": True}
        if ext in TEXT_EXTRACTABLE:
            try:
                text = extract_text(row["filename"], path.read_bytes())
            except Exception:  # noqa: BLE001
                text = ""
            return {"kind": "extracted", "text": text or "(aucun texte trouvé)",
                    "message": "LibreOffice n'est pas installé : aperçu en texte seul."}
        return {"kind": "none", "message": "Installe LibreOffice pour prévisualiser ce format."}

    @app.get("/api/files/{file_id}/converted")
    def converted(file_id: int):
        if not soffice:
            raise HTTPException(404, "LibreOffice n'est pas installé.")
        path = ensure_local(file_id)
        with db.connect() as conn:
            row = file_row(conn, file_id)
        try:
            pdf = convert_to_pdf(path, cfg.cache_dir, f"{file_id}-{row['timemodified']}", soffice)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(500, f"Conversion impossible : {e}") from None
        return FileResponse(pdf, media_type="application/pdf")

    @app.post("/api/files/{file_id}/ignore")
    def ignore_file(file_id: int, body: IgnoreIn) -> dict:
        with db.connect() as conn:
            row = file_row(conn, file_id)
            set_rule(conn, "file", row["key"], row["course_id"], body.ignored, row["filename"])
        return {"ok": True}

    # ------------------------------------------------------------ règles
    @app.get("/api/rules")
    def list_rules() -> list[dict]:
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT r.*, c.display_name AS course_name FROM rules r"
                " LEFT JOIN courses c ON c.id = COALESCE(r.course_id, CASE WHEN r.kind='course'"
                " THEN CAST(r.value AS INTEGER) END) ORDER BY r.created DESC"
            ).fetchall()
        return [dict(r, kind_label=KIND_LABELS.get(r["kind"], r["kind"])) for r in rows]

    @app.post("/api/rules")
    def add_rule(body: RuleIn) -> dict:
        if body.kind not in KINDS:
            raise HTTPException(400, "Type de règle inconnu.")
        if body.kind in ("section", "file") and body.course_id is None:
            raise HTTPException(400, "Ce type de règle demande un cours.")
        try:
            value = normalize_rule_value(body.kind, body.value)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        with db.connect() as conn:
            set_rule(conn, body.kind, value, body.course_id, True, body.label)
            rid = conn.execute("SELECT MAX(id) FROM rules").fetchone()[0]
        return {"ok": True, "id": rid}

    @app.delete("/api/rules/{rule_id}")
    def delete_rule(rule_id: int) -> dict:
        with db.connect() as conn:
            conn.execute("DELETE FROM rules WHERE id=?", (rule_id,))
        return {"ok": True}

    # ------------------------------------------------------------ notifications & réglages
    @app.get("/api/notifications")
    def notifications(limit: int = 50) -> list[dict]:
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT n.*, c.display_name AS course_name FROM notifications n"
                " LEFT JOIN courses c ON c.id=n.course_id ORDER BY n.id DESC LIMIT ?", (min(limit, 200),)
            ).fetchall()
        return [dict(r) for r in rows]

    @app.post("/api/notifications/read")
    def read_notifications(body: ReadIn) -> dict:
        with db.connect() as conn:
            if body.ids:
                marks = ",".join("?" * len(body.ids))
                conn.execute(f"UPDATE notifications SET read=1 WHERE id IN ({marks})", body.ids)
            else:
                conn.execute("UPDATE notifications SET read=1")
        return {"ok": True}

    @app.put("/api/settings")
    def put_settings(body: SettingsIn) -> dict:
        with db.connect() as conn:
            if body.ics_url is not None:
                url = body.ics_url.strip()
                if url and not url.lower().startswith(("http://", "https://", "webcal://")):
                    raise HTTPException(400, "L'URL de l'agenda doit commencer par https:// ou webcal://")
                set_setting(conn, "ics_url", url or None)
                (cfg.cache_dir / "agenda.ics").unlink(missing_ok=True)
            if body.windows_notifications is not None:
                set_setting(conn, "windows_notifications", "1" if body.windows_notifications else "0")
        return {"ok": True}

    # ------------------------------------------------------------ front
    dist = cfg.frontend_dist

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> Response:
        if path.startswith("api/"):
            raise HTTPException(404, "Route inconnue.")
        index = dist / "index.html"
        if not index.exists():
            return HTMLResponse(
                "<h1>Front non buildé</h1><p>Lance <code>.\\setup.ps1</code> (ou <code>npm run build</code> "
                "dans <code>frontend</code>).</p>", status_code=503)
        if path:
            target = (dist / path).resolve()
            if dist.resolve() in target.parents and target.is_file():
                return FileResponse(target)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return app


def run() -> None:
    import os
    import sys

    import uvicorn

    # Sous pythonw.exe (lancement en arrière-plan) il n'y a pas de console.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")
    cfg = C.AppConfig()
    cfg.ensure_dirs()
    setup_logging(log_file=cfg.data_dir / "server.log")
    app = create_app(cfg)
    log.info("Mon Moodle : http://%s:%s", C.LISTEN_HOST, cfg.port)
    # Écoute uniquement sur 127.0.0.1 (jamais 0.0.0.0).
    uvicorn.run(app, host=C.LISTEN_HOST, port=cfg.port, log_level="warning", access_log=False, log_config=None)
