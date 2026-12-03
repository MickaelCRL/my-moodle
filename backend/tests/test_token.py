import base64

import pytest

from app.token_parse import TokenParseError, mask_token, parse_token

TOKEN = "0123456789abcdef0123456789abcdef"


def b64(s: str) -> str:
    return base64.b64encode(s.encode()).decode()


def test_full_link():
    link = "moodlemobile://token=" + b64(f"signature123:::{TOKEN}:::privatetoken456")
    assert parse_token(link) == TOKEN


def test_location_header_line():
    line = "Location: moodlemobile://token=" + b64(f"sig:::{TOKEN}:::priv")
    assert parse_token(line) == TOKEN


def test_link_with_url_encoded_padding_and_quotes():
    payload = b64(f"s:::{TOKEN}:::p").replace("=", "%3D")
    assert parse_token(f'  "moodlemobile://token={payload}"  ') == TOKEN


def test_link_without_padding():
    assert parse_token("moodlemobile://token=" + b64(f"ab:::{TOKEN}:::cd").rstrip("=")) == TOKEN


def test_raw_token():
    assert parse_token(TOKEN) == TOKEN


def test_raw_base64_payload():
    assert parse_token(b64(f"sig:::{TOKEN}:::priv")) == TOKEN


def test_alphanumeric_token_not_mistaken_for_base64():
    # 32 caractères alphanumériques qui se décodent en base64 mais sans ':::'
    tok = "QUJDREVGR0hJSktMTU5PUFFSU1RVVldY"
    assert parse_token(tok) == tok


@pytest.mark.parametrize("bad", ["", "   ", "moodlemobile://token=!!!", "abc", "tok en with spaces 1234567890",
                                 "moodlemobile://token=" + b64("sig:::short:::p"),
                                 "moodlemobile://token=" + b64("sig:::bad-chars-token!!:::p")])
def test_invalid(bad):
    with pytest.raises(TokenParseError):
        parse_token(bad)


def test_length_limits():
    assert parse_token("a" * 16) == "a" * 16
    assert parse_token("a" * 128) == "a" * 128
    with pytest.raises(TokenParseError):
        parse_token("a" * 15)
    with pytest.raises(TokenParseError):
        parse_token("a" * 129)


def test_mask():
    assert mask_token(TOKEN) == "0123…ef"
    assert TOKEN not in mask_token(TOKEN)
    assert mask_token(None) == ""
