import io
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

_TMP_DIR = tempfile.TemporaryDirectory()
os.environ["LINKS_DB"] = str(Path(_TMP_DIR.name) / "test-links.db")

import db
import app as app_module


@pytest.fixture(autouse=True)
def clean_db():
    conn = db.connect()
    try:
        conn.execute("DELETE FROM clicks")
        conn.execute("DELETE FROM links")
        conn.commit()
    finally:
        conn.close()
    yield


@pytest.fixture
def client():
    with TestClient(app_module.app) as test_client:
        yield test_client


def create_link(client, *, url="https://example.com/page", **kwargs):
    payload = {"url": url, **kwargs}
    return client.post("/api/links", json=payload)


def insert_link(code, url="https://example.com", expires_at=None):
    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO links (code, url, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (code, url, datetime.now(timezone.utc).isoformat(), expires_at),
        )
        conn.commit()
    finally:
        conn.close()


def test_create_link_generates_six_character_code(client):
    response = create_link(client)

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"code", "short_url", "url", "expires_at"}
    assert len(body["code"]) == 6
    assert body["code"].isalnum()
    assert body["short_url"] == f"http://testserver/{body['code']}"
    assert body["url"] == "https://example.com/page"
    assert body["expires_at"] is None

    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT * FROM links WHERE code = ?", (body["code"],)
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    assert datetime.fromisoformat(row["created_at"]).tzinfo is not None
    assert row["url"] == "https://example.com/page"


def test_create_link_with_alias_and_expiry(client):
    before = datetime.now(timezone.utc)
    response = create_link(client, alias="my-link_1", expires_days=2)
    after = datetime.now(timezone.utc)

    assert response.status_code == 201
    body = response.json()
    assert body["code"] == "my-link_1"
    assert body["short_url"] == "http://testserver/my-link_1"
    expires = datetime.fromisoformat(body["expires_at"])
    assert before + timedelta(days=2) <= expires <= after + timedelta(days=2)


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "ftp://example.com/file",
        "https://",
        "http:///only-a-path",
        "",
        "https://example.com/" + "a" * 2030,
    ],
)
def test_invalid_urls_are_rejected(client, url):
    response = create_link(client, url=url)
    assert response.status_code == 422
    assert client.get("/api/links").json() == []


def test_url_with_exactly_2048_characters_is_allowed(client):
    prefix = "https://example.com/"
    url = prefix + "a" * (2048 - len(prefix))
    assert len(url) == 2048

    response = create_link(client, url=url)
    assert response.status_code == 201


@pytest.mark.parametrize(
    "alias",
    ["ab", "a" * 33, "bad alias", "bad.alias", "abc!", "api", "static", ""],
)
def test_invalid_aliases_are_rejected(client, alias):
    response = create_link(client, alias=alias)
    assert response.status_code == 422
    assert client.get("/api/links").json() == []


@pytest.mark.parametrize("alias", ["abc", "a" * 32, "A-b_9"])
def test_alias_length_boundaries_are_allowed(client, alias):
    response = create_link(client, alias=alias)
    assert response.status_code == 201
    assert response.json()["code"] == alias


def test_http_url_is_allowed(client):
    response = create_link(client, url="http://example.com/path?q=1")
    assert response.status_code == 201
    assert response.json()["url"] == "http://example.com/path?q=1"


def test_duplicate_alias_returns_409_and_keeps_original(client):
    first = create_link(client, url="https://example.com/first", alias="taken")
    assert first.status_code == 201

    second = create_link(client, url="https://example.com/second", alias="taken")
    assert second.status_code == 409

    redirect = client.get("/taken", follow_redirects=False)
    assert redirect.status_code == 302
    assert redirect.headers["location"] == "https://example.com/first"


@pytest.mark.parametrize("days", [0, -1, 3651, 100000])
def test_invalid_expiry_is_rejected(client, days):
    response = create_link(client, expires_days=days)
    assert response.status_code == 422


def test_maximum_expiry_is_allowed(client):
    response = create_link(client, expires_days=3650)
    assert response.status_code == 201
    assert response.json()["expires_at"] is not None


def test_list_links_newest_first_with_click_counts(client):
    first = create_link(client, alias="first").json()
    second = create_link(client, alias="second").json()
    assert first["code"] == "first"
    assert second["code"] == "second"

    assert client.get("/first", follow_redirects=False).status_code == 302
    assert client.get("/first", follow_redirects=False).status_code == 302

    response = client.get("/api/links")
    assert response.status_code == 200
    links = response.json()
    assert [link["code"] for link in links] == ["second", "first"]
    assert links[0]["clicks"] == 0
    assert links[1]["clicks"] == 2
    assert links[1]["url"] == "https://example.com/page"
    assert set(links[1]) == {"code", "url", "created_at", "expires_at", "clicks"}


def test_redirect_records_click(client):
    create_link(client, alias="click-me")

    response = client.get("/click-me", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == "https://example.com/page"

    stats = client.get("/api/links/click-me/stats").json()
    assert stats["total"] == 1


def test_redirect_missing_link_returns_404(client):
    assert client.get("/not-there", follow_redirects=False).status_code == 404


def test_expired_link_returns_410_without_click(client):
    create_link(client, alias="expired")
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()

    conn = db.connect()
    try:
        conn.execute(
            "UPDATE links SET expires_at = ? WHERE code = ?", (past, "expired")
        )
        conn.commit()
    finally:
        conn.close()

    response = client.get("/expired", follow_redirects=False)
    assert response.status_code == 410
    assert client.get("/api/links/expired/stats").json()["total"] == 0
    assert client.get("/api/links").json()[0]["clicks"] == 0


def test_stats_missing_link_returns_404(client):
    assert client.get("/api/links/missing/stats").status_code == 404


def test_stats_total_and_daily_counts(client):
    create_link(client, alias="stats")
    assert client.get("/stats", follow_redirects=False).status_code == 302
    assert client.get("/stats", follow_redirects=False).status_code == 302

    old_date = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO clicks (code, clicked_at) VALUES (?, ?)",
            ("stats", f"{old_date}T12:00:00+00:00"),
        )
        conn.commit()
    finally:
        conn.close()

    response = client.get("/api/links/stats/stats")
    assert response.status_code == 200
    body = response.json()
    assert body["code"] == "stats"
    assert body["total"] == 3
    assert len(body["daily"]) == 2
    assert body["daily"][0] == {"date": old_date, "count": 1}
    assert body["daily"][1]["count"] == 2
    assert [item["date"] for item in body["daily"]] == sorted(
        item["date"] for item in body["daily"]
    )


def test_qr_returns_png(client):
    create_link(client, alias="qr-code")

    response = client.get("/api/links/qr-code/qr")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content.startswith(b"\x89PNG\r\n\x1a\n")
    image = Image.open(io.BytesIO(response.content))
    assert image.format == "PNG"


def test_qr_missing_link_returns_404(client):
    assert client.get("/api/links/missing/qr").status_code == 404


def test_random_code_collision_is_retried(client, monkeypatch):
    insert_link("AAAAAA")

    choices = iter("AAAAAABBBBBB")
    monkeypatch.setattr(app_module.secrets, "choice", lambda _alphabet: next(choices))

    response = create_link(client)
    assert response.status_code == 201
    assert response.json()["code"] == "BBBBBB"
    assert {item["code"] for item in client.get("/api/links").json()} == {
        "AAAAAA",
        "BBBBBB",
    }


def test_index_file_is_served_from_static(client, tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<h1>Link Kısaltıcı</h1>", encoding="utf-8")
    monkeypatch.setattr(app_module, "STATIC_DIR", tmp_path)

    response = client.get("/")
    assert response.status_code == 200
    assert "Link Kısaltıcı" in response.text


def test_missing_index_returns_404_without_crashing(client, tmp_path, monkeypatch):
    empty_static = tmp_path / "static"
    empty_static.mkdir()
    monkeypatch.setattr(app_module, "STATIC_DIR", empty_static)

    assert client.get("/").status_code == 404
