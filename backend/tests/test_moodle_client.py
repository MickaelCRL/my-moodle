import json
import logging
from urllib.parse import parse_qs

import httpx
import pytest

from app.logsafe import RedactFilter, redact, register_secret
from app.moodle import (MoodleClient, MoodleError, TokenExpired, TooLarge, UnsafeURL, flatten_params,
                        validate_moodle_url, with_token)

TOKEN = "0123456789abcdef0123456789abcdef"


def make_client(handler) -> MoodleClient:
    return MoodleClient(TOKEN, transport=httpx.MockTransport(handler))


def test_flatten_params():
    assert flatten_params({"courseids": [5, 7], "a": True, "b": None, "c": {"x": 1}}) == [
        ("courseids[0]", "5"), ("courseids[1]", "7"), ("a", "1"), ("c[x]", "1")]


def test_call_sends_expected_request():
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["ua"] = request.headers["user-agent"]
        seen["form"] = parse_qs(request.content.decode())
        return httpx.Response(200, json={"userid": 42, "fullname": "Moi"})

    with make_client(handler) as c:
        assert c.site_info()["userid"] == 42
    assert seen["url"] == "https://moodle.myefrei.fr/webservice/rest/server.php"
    assert seen["ua"] == "MoodleMobile"
    assert seen["form"]["wstoken"] == [TOKEN]
    assert seen["form"]["wsfunction"] == ["core_webservice_get_site_info"]
    assert seen["form"]["moodlewsrestformat"] == ["json"]


def test_error_in_json_with_http_200():
    def handler(request):
        return httpx.Response(200, json={"exception": "moodle_exception", "errorcode": "nopermissions",
                                         "message": "Pas le droit"})

    with make_client(handler) as c, pytest.raises(MoodleError) as ei:
        c.call("x")
    assert ei.value.errorcode == "nopermissions"
    assert not isinstance(ei.value, TokenExpired)


@pytest.mark.parametrize("code", ["invalidtoken", "accessexception"])
def test_expired_token(code):
    def handler(request):
        return httpx.Response(200, json={"exception": "x", "errorcode": code, "message": "m"})

    with make_client(handler) as c, pytest.raises(TokenExpired):
        c.site_info()


def test_non_json_response():
    with make_client(lambda r: httpx.Response(200, text="<html>")) as c, pytest.raises(MoodleError):
        c.call("x")


@pytest.mark.parametrize("url", [
    "http://moodle.myefrei.fr/a.pdf",
    "https://evil.com/moodle.myefrei.fr/a.pdf",
    "https://moodle.myefrei.fr.evil.com/a.pdf",
    "https://user:pw@moodle.myefrei.fr/a.pdf",
    "https://moodle.myefrei.fr:8443/a.pdf",
    "file:///etc/passwd",
    "https://[bad",
])
def test_unsafe_urls(url):
    with pytest.raises(UnsafeURL):
        validate_moodle_url(url)


def test_with_token_keeps_query():
    url = with_token("https://moodle.myefrei.fr/webservice/pluginfile.php/1/a.pdf?forcedownload=1&token=old", TOKEN)
    assert url == f"https://moodle.myefrei.fr/webservice/pluginfile.php/1/a.pdf?forcedownload=1&token={TOKEN}"


def test_download_ok(tmp_path):
    def handler(request):
        assert request.url.params["token"] == TOKEN
        return httpx.Response(200, content=b"%PDF-1.4 data", headers={"content-type": "application/pdf"})

    dest = tmp_path / "x" / "a.pdf"
    with make_client(handler) as c:
        assert c.download("https://moodle.myefrei.fr/webservice/pluginfile.php/1/a.pdf", dest, 10_000) == 13
    assert dest.read_bytes() == b"%PDF-1.4 data"
    assert not (tmp_path / "x" / "a.pdf.part").exists()


def test_download_refuses_other_host(tmp_path):
    called = []
    with make_client(lambda r: called.append(r) or httpx.Response(200)) as c, pytest.raises(UnsafeURL):
        c.download("https://example.com/a.pdf", tmp_path / "a.pdf", 1000)
    assert called == []  # aucune requête, le token n'est jamais parti


def test_download_refuses_redirect_to_other_host(tmp_path):
    requests = []

    def handler(request):
        requests.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://evil.example/steal"})

    with make_client(handler) as c, pytest.raises(UnsafeURL):
        c.download("https://moodle.myefrei.fr/webservice/pluginfile.php/1/a.pdf", tmp_path / "a.pdf", 1000)
    assert len(requests) == 1 and requests[0].startswith("https://moodle.myefrei.fr/")


def test_download_too_large(tmp_path):
    def handler(request):
        return httpx.Response(200, content=b"x" * 50, headers={"content-length": "50"})

    with make_client(handler) as c, pytest.raises(TooLarge):
        c.download("https://moodle.myefrei.fr/f/a.pdf", tmp_path / "a.pdf", 10)
    assert not (tmp_path / "a.pdf").exists()


def test_download_json_error_means_expired(tmp_path):
    def handler(request):
        return httpx.Response(200, content=json.dumps({"errorcode": "invalidtoken", "message": "x"}).encode(),
                              headers={"content-type": "application/json"})

    with make_client(handler) as c, pytest.raises(TokenExpired):
        c.download("https://moodle.myefrei.fr/f/a.pdf", tmp_path / "a.pdf", 1000)


def test_redaction():
    register_secret(TOKEN)
    assert TOKEN not in redact(f"GET https://x/?token={TOKEN}&a=1")
    assert redact("wstoken=abc&x=1") == "wstoken=***&x=1"
    assert TOKEN not in redact(f"erreur avec {TOKEN} dedans")


def test_log_filter_hides_token(caplog):
    register_secret(TOKEN)
    logger = logging.getLogger("test.redact")
    caplog.handler.addFilter(RedactFilter())
    with caplog.at_level(logging.INFO):
        logger.info("url=%s", f"https://moodle.myefrei.fr/x?token={TOKEN}")
    assert TOKEN not in caplog.text
    assert "token=***" in caplog.text
