"""Moteur de synchronisation avec Moodle."""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable

import httpx

from . import config as C
from .courses import clean_display_name, parse_shortname
from .db import Database, get_setting, set_setting
from .detector import LEVEL_LABELS, analyze_document
from .filetypes import extension
from .filters import course_ignore_reason, file_ignore_reason, rules_from_rows
from .moodle import MoodleClient, MoodleError, TokenExpired, TooLarge, UnsafeURL
from .notify import Notifier
from .textutil import html_to_text, safe_filename

log = logging.getLogger(__name__)

SKIPPED_MODNAMES = {"page", "book", "url", "label"}
DETECT_EXTS = {"pdf", "docx", "pptx"}


def plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def mark_token_expired(db: Database, notifier: Notifier) -> None:
    with db.connect() as conn:
        already = get_setting(conn, "token_status") == "expired"
        set_setting(conn, "token_status", "expired")
    if not already:
        notifier.add("token", "Token Moodle expiré",
                     "Les synchros sont en pause : recolle un nouveau token dans Réglages.")


class SyncEngine:
    def __init__(
        self,
        db: Database,
        cfg: C.AppConfig,
        notifier: Notifier,
        client_factory: Callable[[str], MoodleClient] = MoodleClient,
        clock: Callable[[], float] = time.time,
    ):
        self.db = db
        self.cfg = cfg
        self.notifier = notifier
        self.client_factory = client_factory
        self.clock = clock
        self._lock = threading.Lock()
        self.running = False
        self.phase = ""

    # ------------------------------------------------------------------
    def run(self, trigger: str = "manuel") -> dict[str, Any]:
        if not self._lock.acquire(blocking=False):
            return {"ok": False, "status": "running", "message": "Synchro déjà en cours."}
        self.running = True
        started = self.clock()
        result: dict[str, Any]
        try:
            result = self._run()
        except TokenExpired:
            mark_token_expired(self.db, self.notifier)
            result = {"ok": False, "status": "expired", "message": "Token expiré : synchro arrêtée."}
        except (httpx.HTTPError, MoodleError) as e:
            log.warning("Synchro en échec : %s", e)
            result = {"ok": False, "status": "error", "message": f"Erreur de connexion à Moodle : {e}"}
        except Exception as e:  # noqa: BLE001
            log.exception("Synchro en échec")
            result = {"ok": False, "status": "error", "message": f"Erreur interne : {e}"}
        finally:
            self.running = False
            self.phase = ""
            self._lock.release()
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO sync_log(started, finished, ok, trigger, message) VALUES(?,?,?,?,?)",
                (started, self.clock(), 1 if result.get("ok") else 0, trigger, result.get("message", "")),
            )
            if result.get("ok"):
                set_setting(conn, "last_sync", self.clock())
            set_setting(conn, "last_sync_result", json.dumps(result, ensure_ascii=False))
        return result

    # ------------------------------------------------------------------
    def _run(self) -> dict[str, Any]:
        with self.db.connect() as conn:
            token = get_setting(conn, "token")
            status = get_setting(conn, "token_status")
            userid = get_setting(conn, "userid")
        if not token or not userid:
            return {"ok": False, "status": "notoken", "message": "Pas de token : connecte-toi d'abord."}
        if status == "expired":
            return {"ok": False, "status": "expired", "message": "Token expiré : recolle un token."}

        stats: dict[str, Any] = defaultdict(int)
        client = self.client_factory(token)
        try:
            self.phase = "cours"
            courses = self._sync_courses(client, int(userid), stats)
            active = [c for c in courses if not c["ignored_reason"]]
            for c in active:
                self.phase = f"fichiers · {c['display_name']}"
                self._sync_files(client, c, stats)
            self.phase = "échéances"
            self._sync_events(client, stats)
            for c in active:
                self.phase = f"notes · {c['display_name']}"
                self._sync_grades(client, c, int(userid), stats)
            self.phase = "annonces"
            self._sync_announcements(client, active, stats)
            self.phase = "téléchargements"
            self._download_pending(client, stats)
            self.phase = "consignes IA"
            self._detect(client, stats)
        finally:
            client.close()

        parts = []
        if stats["new_files"]:
            parts.append(plural(stats["new_files"], "nouveau fichier", "nouveaux fichiers"))
        if stats["downloaded"]:
            parts.append(plural(stats["downloaded"], "téléchargé", "téléchargés"))
        if stats["new_grades"]:
            parts.append(plural(stats["new_grades"], "nouvelle note", "nouvelles notes"))
        if stats["new_announcements"]:
            parts.append(plural(stats["new_announcements"], "nouvelle annonce", "nouvelles annonces"))
        message = "Synchro terminée" + (" : " + ", ".join(parts) if parts else ", rien de neuf.")
        return {"ok": True, "status": "done", "message": message, "stats": dict(stats)}

    # --- cours -------------------------------------------------------------
    def _rules(self, conn: sqlite3.Connection):
        return rules_from_rows(conn.execute("SELECT * FROM rules").fetchall())

    def _sync_courses(self, client: MoodleClient, userid: int, stats) -> list[dict]:
        raw = client.users_courses(userid)
        now = self.clock()
        out: list[dict] = []
        later: list[tuple] = []  # notifications envoyées après la transaction (sinon base verrouillée)
        with self.db.connect() as conn:
            first_ever = conn.execute("SELECT COUNT(*) FROM courses").fetchone()[0] == 0
            rules = self._rules(conn)
            seen_ids = []
            for c in raw:
                cid = int(c["id"])
                seen_ids.append(cid)
                shortname = c.get("shortname") or ""
                info = parse_shortname(shortname)
                display = clean_display_name(c.get("fullname") or c.get("displayname"), shortname)
                existing = conn.execute("SELECT * FROM courses WHERE id=?", (cid,)).fetchone()
                if existing is None:
                    conn.execute(
                        "INSERT INTO courses(id, shortname, fullname, display_name, code, semester, year_start,"
                        " year_end, enrolled, initial, first_seen, last_seen) VALUES(?,?,?,?,?,?,?,?,1,?,?,?)",
                        (cid, shortname, c.get("fullname"), display, info.code, info.semester,
                         info.year_start, info.year_end, 1 if first_ever else 0, now, now),
                    )
                    if not first_ever:
                        stats["new_courses"] += 1
                        later.append(("course", "Nouveau cours", display, cid))
                else:
                    conn.execute(
                        "UPDATE courses SET shortname=?, fullname=?, display_name=?, code=?, semester=?,"
                        " year_start=?, year_end=?, enrolled=1, last_seen=? WHERE id=?",
                        (shortname, c.get("fullname"), display, info.code, info.semester,
                         info.year_start, info.year_end, now, cid),
                    )
                row = dict(conn.execute("SELECT * FROM courses WHERE id=?", (cid,)).fetchone())
                row["ignored_reason"] = course_ignore_reason(row, rules)
                out.append(row)
            if seen_ids:
                marks = ",".join("?" * len(seen_ids))
                conn.execute(f"UPDATE courses SET enrolled=0 WHERE id NOT IN ({marks})", seen_ids)
        for args in later:
            self.notifier.add(*args)
        stats["courses"] = len(out)
        return out

    # --- fichiers ------------------------------------------------------------
    def _sync_files(self, client: MoodleClient, course: dict, stats) -> None:
        cid = course["id"]
        try:
            sections = client.course_contents(cid)
        except TokenExpired:
            raise
        except MoodleError as e:
            log.warning("Contenu du cours %s indisponible : %s", cid, e.errorcode)
            return  # on ne marque rien « plus dispo » si la lecture a échoué
        now = self.clock()
        initial = not course["contents_synced"]
        new_names: list[str] = []
        missing_names: list[str] = []

        with self.db.connect() as conn:
            rules = self._rules(conn)
            seen_keys: set[str] = set()
            for section in sections or []:
                snum = section.get("section")
                sname = section.get("name") or (f"Section {snum}" if snum is not None else "")
                for module in section.get("modules") or []:
                    if module.get("modname") in SKIPPED_MODNAMES:
                        continue
                    for content in module.get("contents") or []:
                        if content.get("type") != "file" or not content.get("fileurl"):
                            continue
                        filepath = content.get("filepath") or "/"
                        filename = content.get("filename") or "sans_nom"
                        key = f"{module.get('id')}:{filepath}{filename}"
                        if key in seen_keys:
                            continue
                        seen_keys.add(key)
                        values = dict(
                            section_num=snum, section_name=sname, module_id=module.get("id"),
                            module_name=module.get("name"), module_url=module.get("url"),
                            modname=module.get("modname"), filename=filename, filepath=filepath,
                            filesize=int(content.get("filesize") or 0),
                            timemodified=int(content.get("timemodified") or 0),
                            fileurl=content.get("fileurl"), mimetype=content.get("mimetype"),
                        )
                        row = conn.execute(
                            "SELECT * FROM files WHERE course_id=? AND key=?", (cid, key)
                        ).fetchone()
                        if row is None:
                            conn.execute(
                                "INSERT INTO files(course_id, key, section_num, section_name, module_id,"
                                " module_name, module_url, modname, filename, filepath, filesize, timemodified,"
                                " fileurl, mimetype, initial, first_seen, last_seen)"
                                " VALUES(:course_id,:key,:section_num,:section_name,:module_id,:module_name,"
                                ":module_url,:modname,:filename,:filepath,:filesize,:timemodified,:fileurl,"
                                ":mimetype,:initial,:now,:now)",
                                dict(values, course_id=cid, key=key, initial=1 if initial else 0, now=now),
                            )
                            if not initial and not file_ignore_reason(dict(values, course_id=cid, key=key), rules):
                                new_names.append(filename)
                        else:
                            sets = ", ".join(f"{k}=:{k}" for k in values)
                            conn.execute(
                                f"UPDATE files SET {sets}, last_seen=:now, missing_since=NULL,"
                                " missing_notified=0 WHERE id=:id",
                                dict(values, now=now, id=row["id"]),
                            )

            # Fichiers disparus de Moodle
            for row in conn.execute(
                "SELECT * FROM files WHERE course_id=? AND missing_since IS NULL", (cid,)
            ).fetchall():
                if row["key"] in seen_keys:
                    continue
                notified = 0
                if not file_ignore_reason(dict(row), rules):
                    missing_names.append(row["filename"])
                    notified = 1
                conn.execute(
                    "UPDATE files SET missing_since=?, missing_notified=? WHERE id=?",
                    (now, notified, row["id"]),
                )
            # Purge : plus dispo depuis 7 jours et jamais téléchargé
            limit = now - C.MISSING_PURGE_DAYS * 86400
            purged = conn.execute(
                "SELECT id FROM files WHERE course_id=? AND missing_since IS NOT NULL AND missing_since < ?"
                " AND local_path IS NULL", (cid, limit),
            ).fetchall()
            for r in purged:
                conn.execute("DELETE FROM detections WHERE file_id=?", (r["id"],))
                conn.execute("DELETE FROM files WHERE id=?", (r["id"],))
            conn.execute("UPDATE courses SET contents_synced=1 WHERE id=?", (cid,))

        name = course["display_name"]
        if new_names:
            stats["new_files"] += len(new_names)
            body = ", ".join(new_names[:5]) + ("…" if len(new_names) > 5 else "")
            self.notifier.add("files", f"{plural(len(new_names), 'nouveau fichier', 'nouveaux fichiers')} · {name}",
                              body, cid)
        if missing_names:
            stats["missing_files"] += len(missing_names)
            body = ", ".join(missing_names[:5]) + ("…" if len(missing_names) > 5 else "")
            self.notifier.add("missing", f"Plus disponible sur Moodle · {name}", body, cid)

    # --- téléchargements -----------------------------------------------------
    def pending_downloads(self, conn: sqlite3.Connection) -> list[sqlite3.Row]:
        rules = self._rules(conn)
        rows = conn.execute(
            "SELECT f.*, c.auto_download, c.shortname AS c_shortname FROM files f JOIN courses c ON c.id=f.course_id"
            " WHERE f.missing_since IS NULL AND f.filesize <= ? AND c.enrolled=1 AND ("
            "  (f.local_path IS NULL AND c.auto_download=1)"
            "  OR (f.local_path IS NOT NULL AND f.timemodified > COALESCE(f.downloaded_timemodified, 0)))",
            (C.MAX_DOWNLOAD_BYTES,),
        ).fetchall()
        out = []
        for r in rows:
            course = {"id": r["course_id"], "shortname": r["c_shortname"]}
            if course_ignore_reason(course, rules) or file_ignore_reason(dict(r), rules):
                continue
            out.append(r)
        return out

    def _download_pending(self, client: MoodleClient, stats) -> None:
        with self.db.connect() as conn:
            pending = self.pending_downloads(conn)
        for row in pending:
            try:
                self.download_file(client, row["id"])
                stats["downloaded"] += 1
            except TokenExpired:
                raise
            except Exception as e:  # noqa: BLE001
                log.warning("Téléchargement en échec (fichier %s) : %s", row["id"], type(e).__name__)
                stats["download_errors"] += 1

    def local_path_for(self, conn: sqlite3.Connection, file_row: sqlite3.Row) -> str:
        course = conn.execute("SELECT display_name FROM courses WHERE id=?", (file_row["course_id"],)).fetchone()
        course_dir = safe_filename(course["display_name"] if course else str(file_row["course_id"]), 80)
        snum = file_row["section_num"]
        section_dir = safe_filename(
            (f"{int(snum):02d} - " if snum is not None else "") + (file_row["section_name"] or "Section"), 80
        )
        parts = [course_dir, section_dir]
        sub = (file_row["filepath"] or "/").strip("/")
        parts += [safe_filename(p, 60) for p in sub.split("/") if p]
        filename = safe_filename(file_row["filename"])
        rel = "/".join(parts + [filename])
        clash = conn.execute(
            "SELECT 1 FROM files WHERE local_path=? AND id<>?", (rel, file_row["id"])
        ).fetchone()
        if clash:
            stem, dot, ext = filename.rpartition(".")
            filename = f"{stem} ({file_row['id']}).{ext}" if dot else f"{filename} ({file_row['id']})"
            rel = "/".join(parts + [filename])
        return rel

    def absolute(self, rel: str) -> Path:
        base = self.cfg.files_dir.resolve()
        path = (base / rel).resolve()
        if base not in path.parents:
            raise UnsafeURL("Chemin local hors du dossier des fichiers.")
        return path

    def download_file(self, client: MoodleClient, file_id: int) -> Path:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
            if row is None:
                raise KeyError(file_id)
            if (row["filesize"] or 0) > C.MAX_DOWNLOAD_BYTES:
                raise TooLarge(row["filesize"])
            rel = row["local_path"] or self.local_path_for(conn, row)
        dest = self.absolute(rel)
        try:
            client.download(row["fileurl"], dest, C.MAX_DOWNLOAD_BYTES)
        except Exception as e:
            with self.db.connect() as conn:
                conn.execute("UPDATE files SET download_error=? WHERE id=?", (type(e).__name__, file_id))
            raise
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE files SET local_path=?, downloaded_timemodified=?, downloaded_at=?, download_error=NULL"
                " WHERE id=?",
                (rel, row["timemodified"], self.clock(), file_id),
            )
        return dest

    # --- échéances -------------------------------------------------------------
    def _sync_events(self, client: MoodleClient, stats) -> None:
        now = self.clock()
        data = client.action_events(int(now), C.EVENTS_LIMIT)
        events = data.get("events", []) if isinstance(data, dict) else []
        with self.db.connect() as conn:
            ids = []
            for e in events:
                ids.append(int(e["id"]))
                course = e.get("course") or {}
                action = e.get("action") or {}
                conn.execute(
                    "INSERT INTO events(id, course_id, name, timesort, url, modulename, action, last_seen)"
                    " VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET course_id=excluded.course_id,"
                    " name=excluded.name, timesort=excluded.timesort, url=excluded.url,"
                    " modulename=excluded.modulename, action=excluded.action, last_seen=excluded.last_seen",
                    (int(e["id"]), course.get("id") or e.get("courseid"), e.get("name") or e.get("activityname"),
                     int(e.get("timesort") or e.get("timestart") or 0), e.get("url") or action.get("url"),
                     e.get("modulename"), action.get("name"), now),
                )
            marks = ",".join("?" * len(ids)) or "NULL"
            conn.execute(f"DELETE FROM events WHERE id NOT IN ({marks})", ids)
            conn.execute(f"DELETE FROM events_done WHERE id NOT IN ({marks})", ids)
        stats["events"] = len(events)

    # --- notes -------------------------------------------------------------------
    def _sync_grades(self, client: MoodleClient, course: dict, userid: int, stats) -> None:
        cid = course["id"]
        try:
            data = client.grade_items(cid, userid)
        except TokenExpired:
            raise
        except MoodleError as e:
            log.info("Notes indisponibles pour le cours %s : %s", cid, e.errorcode)
            return
        usergrades = (data or {}).get("usergrades") or []
        items = usergrades[0].get("gradeitems", []) if usergrades else []
        now = self.clock()
        new_grades: list[str] = []
        with self.db.connect() as conn:
            first = not conn.execute("SELECT grades_synced FROM courses WHERE id=?", (cid,)).fetchone()[0]
            conn.execute("UPDATE courses SET grades_synced=1 WHERE id=?", (cid,))
            for i, it in enumerate(items):
                if it.get("itemtype") == "category":
                    continue
                item_id = int(it["id"])
                raw = it.get("graderaw")
                old = conn.execute(
                    "SELECT graderaw, feedback, graded_at FROM grades WHERE course_id=? AND item_id=?",
                    (cid, item_id),
                ).fetchone()
                feedback = html_to_text(it.get("feedback"))
                grademax = it.get("grademax")
                changed = raw is not None and (old is None or old["graderaw"] != raw)
                if changed and it.get("itemmodule") == "assign" and it.get("iteminstance"):
                    extra = self._assign_feedback(client, int(it["iteminstance"]))
                    feedback = feedback or extra.get("comment", "")
                elif old is not None and not feedback:
                    feedback = old["feedback"] or ""
                graded_at = (old["graded_at"] if old and not changed else (now if raw is not None else None))
                name = it.get("itemname") or ("Total du cours" if it.get("itemtype") == "course" else "Élément")
                conn.execute(
                    "INSERT INTO grades(course_id, item_id, itemname, itemtype, itemmodule, iteminstance, graderaw,"
                    " gradeformatted, grademin, grademax, percentage, feedback, sortorder, graded_at, updated)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(course_id, item_id) DO UPDATE SET"
                    " itemname=excluded.itemname, itemtype=excluded.itemtype, itemmodule=excluded.itemmodule,"
                    " iteminstance=excluded.iteminstance, graderaw=excluded.graderaw,"
                    " gradeformatted=excluded.gradeformatted, grademin=excluded.grademin,"
                    " grademax=excluded.grademax, percentage=excluded.percentage, feedback=excluded.feedback,"
                    " sortorder=excluded.sortorder, graded_at=excluded.graded_at, updated=excluded.updated",
                    (cid, item_id, name, it.get("itemtype"), it.get("itemmodule"), it.get("iteminstance"), raw,
                     it.get("gradeformatted"), it.get("grademin"), grademax, it.get("percentageformatted"),
                     feedback, i, graded_at, now),
                )
                if changed and not first and it.get("itemtype") != "course":
                    new_grades.append(f"{name} : {it.get('gradeformatted') or raw}")
        if new_grades:
            stats["new_grades"] += len(new_grades)
            self.notifier.add("grade", f"Nouvelle note · {course['display_name']}", "\n".join(new_grades[:5]), cid)

    def _assign_feedback(self, client: MoodleClient, assignid: int) -> dict:
        try:
            data = client.submission_status(assignid)
        except TokenExpired:
            raise
        except MoodleError:
            return {}
        fb = (data or {}).get("feedback") or {}
        comments = []
        for plugin in fb.get("plugins") or []:
            for field in plugin.get("editorfields") or []:
                text = html_to_text(field.get("text"))
                if text:
                    comments.append(text)
        return {"comment": "\n".join(comments), "grade": html_to_text(fb.get("gradefordisplay"))}

    # --- annonces -------------------------------------------------------------------
    def _sync_announcements(self, client: MoodleClient, courses: list[dict], stats) -> None:
        if not courses:
            return
        try:
            forums = client.forums([c["id"] for c in courses])
        except TokenExpired:
            raise
        except MoodleError as e:
            log.info("Forums indisponibles : %s", e.errorcode)
            return
        by_course: dict[int, list[dict]] = defaultdict(list)
        names = {c["id"]: c["display_name"] for c in courses}
        for forum in forums or []:
            try:
                data = client.forum_discussions(int(forum["id"]), C.ANNOUNCEMENTS_PER_COURSE)
            except TokenExpired:
                raise
            except MoodleError:
                continue
            for d in (data or {}).get("discussions") or []:
                d["_forum"] = forum
                by_course[int(forum.get("course"))].append(d)
        now = self.clock()
        later: list[tuple] = []
        with self.db.connect() as conn:
            already_synced = {
                r[0] for r in conn.execute("SELECT id FROM courses WHERE announcements_synced=1").fetchall()
            }
            marks = ",".join("?" * len(names))
            conn.execute(f"UPDATE courses SET announcements_synced=1 WHERE id IN ({marks})", list(names))
            for cid, discussions in by_course.items():
                if cid not in names:
                    continue
                discussions.sort(key=lambda d: int(d.get("created") or d.get("timemodified") or 0), reverse=True)
                keep = discussions[: C.ANNOUNCEMENTS_PER_COURSE]
                first = cid not in already_synced
                new_subjects = []
                for d in keep:
                    did = int(d.get("discussion") or d["id"])
                    exists = conn.execute("SELECT 1 FROM announcements WHERE id=?", (did,)).fetchone()
                    conn.execute(
                        "INSERT INTO announcements(id, course_id, forum_id, forum_name, subject, message, author,"
                        " created, modified, first_seen, initial) VALUES(?,?,?,?,?,?,?,?,?,?,?)"
                        " ON CONFLICT(id) DO UPDATE SET subject=excluded.subject, message=excluded.message,"
                        " modified=excluded.modified",
                        (did, cid, d["_forum"].get("id"), d["_forum"].get("name"), d.get("subject") or d.get("name"),
                         html_to_text(d.get("message")), d.get("userfullname"), int(d.get("created") or 0),
                         int(d.get("timemodified") or d.get("modified") or 0), now, 1 if first else 0),
                    )
                    if not exists and not first:
                        new_subjects.append(d.get("subject") or d.get("name") or "")
                ids = [int(d.get("discussion") or d["id"]) for d in keep]
                marks = ",".join("?" * len(ids))
                conn.execute(f"DELETE FROM announcements WHERE course_id=? AND id NOT IN ({marks})", [cid, *ids])
                if new_subjects:
                    stats["new_announcements"] += len(new_subjects)
                    later.append(("announcement", f"Nouvelle annonce · {names[cid]}",
                                  "\n".join(new_subjects), cid))
        for args in later:
            self.notifier.add(*args)

    # --- détecteur de consignes IA ---------------------------------------------------
    def detection_candidates(self, conn: sqlite3.Connection) -> list[sqlite3.Row]:
        rules = self._rules(conn)
        since = self.clock() - C.DETECT_RECENT_DAYS * 86400
        rows = conn.execute(
            "SELECT f.*, c.shortname AS c_shortname FROM files f JOIN courses c ON c.id=f.course_id"
            " LEFT JOIN detections d ON d.file_id=f.id"
            " WHERE f.missing_since IS NULL AND c.enrolled=1 AND f.filesize <= ? AND f.timemodified >= ?"
            " AND (d.file_id IS NULL OR d.timemodified < f.timemodified)"
            " ORDER BY f.timemodified DESC",
            (C.DETECT_MAX_BYTES, since),
        ).fetchall()
        out = []
        for r in rows:
            if extension(r["filename"]) not in DETECT_EXTS:
                continue
            if course_ignore_reason({"id": r["course_id"], "shortname": r["c_shortname"]}, rules):
                continue
            if file_ignore_reason(dict(r), rules):
                continue
            out.append(r)
            if len(out) >= C.DETECT_PER_SYNC:
                break
        return out

    def _detect(self, client: MoodleClient, stats) -> None:
        with self.db.connect() as conn:
            candidates = self.detection_candidates(conn)
        alerts: dict[int, list[str]] = defaultdict(list)
        for row in candidates:
            previous_level = 0
            with self.db.connect() as conn:
                prev = conn.execute("SELECT level FROM detections WHERE file_id=?", (row["id"],)).fetchone()
                if prev:
                    previous_level = prev["level"]
            try:
                data = self._file_bytes(client, row)
                result = analyze_document(row["filename"], data)
                level, findings, error = result.level, result.findings, None
            except TokenExpired:
                raise
            except Exception as e:  # noqa: BLE001
                log.info("Analyse impossible (fichier %s) : %s", row["id"], type(e).__name__)
                level, findings, error = 0, [], type(e).__name__
            with self.db.connect() as conn:
                conn.execute(
                    "INSERT INTO detections(file_id, timemodified, level, findings, analyzed_at, error)"
                    " VALUES(?,?,?,?,?,?) ON CONFLICT(file_id) DO UPDATE SET timemodified=excluded.timemodified,"
                    " level=excluded.level, findings=excluded.findings, analyzed_at=excluded.analyzed_at,"
                    " error=excluded.error",
                    (row["id"], row["timemodified"], level, json.dumps(findings, ensure_ascii=False),
                     self.clock(), error),
                )
            stats["analyzed"] += 1
            if level >= 2 and level > previous_level:
                alerts[row["course_id"]].append(f"{row['filename']} ({LEVEL_LABELS[level]})")
        for cid, files in alerts.items():
            stats["ai_alerts"] += len(files)
            with self.db.connect() as conn:
                course = conn.execute("SELECT display_name FROM courses WHERE id=?", (cid,)).fetchone()
            self.notifier.add("ai", f"Consigne IA détectée · {course['display_name'] if course else cid}",
                              "\n".join(files), cid)

    def _file_bytes(self, client: MoodleClient, row: sqlite3.Row) -> bytes:
        if row["local_path"] and (row["downloaded_timemodified"] or 0) >= (row["timemodified"] or 0):
            path = self.absolute(row["local_path"])
            if path.exists():
                return path.read_bytes()
        # Lu en mémoire pour l'analyse, pas rangé dans le dossier des fichiers.
        return client.fetch_bytes(row["fileurl"], C.DETECT_MAX_BYTES)
