"""API HTTP (FastAPI TestClient) avec le faux client Moodle."""
import base64
import time

import pytest
from fastapi.testclient import TestClient

import app.main as main_mod
from app.db import get_setting
from tests.conftest import NOW, TOKEN, FakeClient, module
from tests.test_detector import make_docx, wp, wr

H = {"X-App": "my-moodle"}


@pytest.fixture
def api(cfg, state, monkeypatch):
    monkeypatch.setattr(main_mod, "find_soffice", lambda: None)
    app = main_mod.create_app(cfg, client_factory=lambda t: FakeClient(state), clock=lambda: NOW)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        client.app_state = app.state
        yield client


def wait_sync(api):
    for _ in range(200):
        if not api.app_state.engine.running:
            return
        time.sleep(0.02)


def connect(api):
    link = "moodlemobile://token=" + base64.b64encode(f"sig:::{TOKEN}:::priv".encode()).decode()
    r = api.post("/api/token", json={"value": link}, headers=H)
    assert r.status_code == 200, r.text
    time.sleep(0.05)
    wait_sync(api)
    return r


def test_csrf_header_required(api):
    assert api.post("/api/token", json={"value": TOKEN}).status_code == 403
    assert api.post("/api/sync").status_code == 403
    assert api.delete("/api/token").status_code == 403


def test_foreign_host_rejected(api):
    assert api.get("/api/status", headers={"host": "evil.example"}).status_code == 400
    assert api.get("/api/status", headers={"host": "localhost:8765"}).status_code == 200


def test_status_disconnected(api):
    s = api.get("/api/status").json()
    assert s["connected"] is False and s["launch_url"].startswith("https://moodle.myefrei.fr/admin/tool/mobile/")


def test_connect_flow_and_token_never_returned(api, cfg):
    r = connect(api)
    assert r.json()["fullname"] == "Moi Étudiant"
    s = api.get("/api/status")
    assert s.json()["connected"] and s.json()["token_status"] == "ok"
    for resp in (r, s, api.get("/api/courses"), api.get("/api/notifications")):
        assert TOKEN not in resp.text
    with api.app_state.db.connect() as conn:
        assert get_setting(conn, "token") == TOKEN and get_setting(conn, "userid") == "42"


def test_bad_token(api, state):
    r = api.post("/api/token", json={"value": "pas un token"}, headers=H)
    assert r.status_code == 400 and "Format" in r.json()["detail"]
    state["expired"] = True
    r = api.post("/api/token", json={"value": TOKEN}, headers=H)
    assert r.status_code == 400 and "refuse" in r.json()["detail"]


def test_disconnect(api):
    connect(api)
    assert api.delete("/api/token", headers=H).json()["ok"]
    assert api.get("/api/status").json()["connected"] is False
    assert api.post("/api/sync", headers=H).status_code == 409


def test_courses_and_ignore(api):
    connect(api)
    data = api.get("/api/courses").json()
    names = [c["display_name"] for g in data["groups"] for c in g["courses"]]
    assert "Algorithmique" in names and "Sport" in names
    assert data["groups"][0]["label"].startswith("S3 · 2026-2027")
    assert api.patch("/api/courses/2", json={"ignored": True}, headers=H).json()["ok"]
    data = api.get("/api/courses").json()
    assert [c["display_name"] for c in data["ignored"]] == ["Sport"]
    api.patch("/api/courses/2", json={"ignored": False}, headers=H)
    assert api.get("/api/courses").json()["ignored"] == []
    api.patch("/api/courses/1", json={"auto_download": True}, headers=H)
    assert api.get("/api/courses/1").json()["course"]["auto_download"] is True
    assert api.get("/api/courses/999").status_code == 404


def test_course_detail_files(api, state):
    state["contents"][1][1]["modules"].append(module(13, "TD groupe B", [{"name": "TD2_groupeB.pdf"}]))
    connect(api)
    r = api.post("/api/rules", json={"kind": "keyword", "value": "groupe B"}, headers=H)
    assert r.status_code == 200
    d = api.get("/api/courses/1").json()
    assert {f["filename"] for f in d["files"]} == {"plan.pdf", "TP1.pdf"}
    assert [f["filename"] for f in d["ignored_files"]] == ["TD2_groupeB.pdf"]
    tp1 = next(f for f in d["files"] if f["filename"] == "TP1.pdf")
    assert tp1["category"] == "tp" and tp1["preview"] == "pdf" and tp1["is_new"] is False
    # ignorer un fichier via le menu ⋯
    api.post(f"/api/files/{tp1['id']}/ignore", json={"ignored": True}, headers=H)
    d = api.get("/api/courses/1").json()
    assert "TP1.pdf" in [f["filename"] for f in d["ignored_files"]]
    api.post(f"/api/files/{tp1['id']}/ignore", json={"ignored": False}, headers=H)
    assert "TP1.pdf" in [f["filename"] for f in api.get("/api/courses/1").json()["files"]]


def test_download_content_preview(api, state):
    state["blobs"] = {"TP1.pdf": b"%PDF-1.4 test", "notes.docx": make_docx(wp(wr("Bonjour le monde"))),
                      "page.html": b"<script>alert(1)</script>"}
    state["contents"][1][1]["modules"] += [module(13, "Notes", [{"name": "notes.docx"}]),
                                           module(14, "HTML", [{"name": "page.html"}])]
    connect(api)
    files = {f["filename"]: f for f in api.get("/api/courses/1").json()["files"]}
    fid = files["TP1.pdf"]["id"]
    assert api.get(f"/api/files/{fid}/content").status_code == 404  # pas encore téléchargé
    r = api.post(f"/api/files/{fid}/download", headers=H)
    assert r.status_code == 200 and r.json()["downloaded"] is True
    c = api.get(f"/api/files/{fid}/content")
    assert c.content == b"%PDF-1.4 test" and c.headers["content-type"] == "application/pdf"
    assert "sandbox" in c.headers["content-security-policy"]
    assert "attachment" in api.get(f"/api/files/{fid}/content?download=1").headers["content-disposition"]
    assert api.get(f"/api/files/{fid}/preview").json() == {"kind": "pdf", "url": f"/api/files/{fid}/content"}
    # Word sans LibreOffice : texte extrait
    p = api.get(f"/api/files/{files['notes.docx']['id']}/preview").json()
    assert p["kind"] == "extracted" and p["text"] == "Bonjour le monde"
    # HTML servi en texte brut, jamais exécuté
    hid = files["page.html"]["id"]
    api.post(f"/api/files/{hid}/download", headers=H)
    assert api.get(f"/api/files/{hid}/content").headers["content-type"].startswith("text/plain")


def test_too_big_file(api, state):
    state["contents"][1][1]["modules"].append(module(13, "Vidéo", [{"name": "cours.mp4", "size": 300 * 1024 ** 2}]))
    connect(api)
    f = next(x for x in api.get("/api/courses/1").json()["files"] if x["filename"] == "cours.mp4")
    assert f["too_big"] is True
    assert api.post(f"/api/files/{f['id']}/download", headers=H).status_code == 413


def test_deadlines(api, state):
    state["events"] = [{"id": 7, "name": "Rendu", "timesort": NOW + 7200, "course": {"id": 1}},
                       {"id": 8, "name": "Quiz", "timesort": NOW + 3600, "course": {"id": 1}}]
    connect(api)
    d = api.get("/api/deadlines").json()
    assert [e["name"] for e in d] == ["Quiz", "Rendu"] and d[0]["course_name"] == "Algorithmique"
    api.patch("/api/deadlines/7", json={"done": True}, headers=H)
    assert [e["done"] for e in api.get("/api/deadlines").json()] == [False, True]
    assert api.patch("/api/deadlines/999", json={"done": True}, headers=H).status_code == 404


def test_rules_validation(api):
    assert api.post("/api/rules", json={"kind": "nope", "value": "x"}, headers=H).status_code == 400
    assert api.post("/api/rules", json={"kind": "section", "value": "1"}, headers=H).status_code == 400
    assert api.post("/api/rules", json={"kind": "extension", "value": " "}, headers=H).status_code == 400
    r = api.post("/api/rules", json={"kind": "extension", "value": ".ZIP"}, headers=H).json()
    rules = api.get("/api/rules").json()
    assert rules[0]["value"] == "zip" and rules[0]["kind_label"] == "Extension"
    api.delete(f"/api/rules/{r['id']}", headers=H)
    assert api.get("/api/rules").json() == []


def test_notifications_and_settings(api):
    api.app_state.engine.notifier.add("files", "Titre", "Corps")
    assert api.get("/api/status").json()["unread_notifications"] == 1
    api.post("/api/notifications/read", json={}, headers=H)
    assert api.get("/api/status").json()["unread_notifications"] == 0
    assert api.put("/api/settings", json={"ics_url": "ftp://x"}, headers=H).status_code == 400
    api.put("/api/settings", json={"ics_url": "webcal://edt.example/cal.ics", "windows_notifications": False},
            headers=H)
    s = api.get("/api/status").json()["settings"]
    assert s == {"ics_url": "webcal://edt.example/cal.ics", "windows_notifications": False}


def test_spa(api, cfg):
    assert api.get("/").status_code == 503
    cfg.frontend_dist.mkdir(parents=True)
    (cfg.frontend_dist / "index.html").write_text("<html>app</html>")
    (cfg.frontend_dist / "app.js").write_text("console.log(1)")
    r = api.get("/")
    assert r.text == "<html>app</html>" and "default-src 'self'" in r.headers["content-security-policy"]
    assert api.get("/app.js").text == "console.log(1)"
    assert api.get("/app.js").headers["content-type"].startswith("text/javascript")
    (cfg.frontend_dist / "worker.mjs").write_text("x")
    assert api.get("/worker.mjs").headers["content-type"].startswith("text/javascript")
    assert api.get("/cours/12").text == "<html>app</html>"
    assert api.get("/..%2F..%2Fsecret").text == "<html>app</html>"
    assert api.get("/api/inconnu").status_code == 404
