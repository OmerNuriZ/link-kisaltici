import io
import os
import sqlite3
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
    assert set(links[1]) == {
        "code",
        "url",
        "created_at",
        "expires_at",
        "clicks",
        "has_password",
        "max_clicks",
    }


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


def test_init_db_migrates_old_schema_without_losing_data(tmp_path, monkeypatch):
    old_db = tmp_path / "old.db"
    conn = sqlite3.connect(old_db)
    try:
        conn.executescript(
            """
            CREATE TABLE links (
                code TEXT PRIMARY KEY,
                url TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT
            );
            CREATE TABLE clicks (
                id INTEGER PRIMARY KEY,
                code TEXT NOT NULL REFERENCES links(code),
                clicked_at TEXT NOT NULL
            );
            INSERT INTO links (code, url, created_at) VALUES
                ('old', 'https://example.com/old', '2024-01-01T00:00:00+00:00');
            INSERT INTO clicks (code, clicked_at) VALUES
                ('old', '2024-01-01T12:00:00+00:00');
            """
        )
        conn.commit()
    finally:
        conn.close()

    monkeypatch.setenv("LINKS_DB", str(old_db))
    db.init_db()
    db.init_db()

    conn = db.connect()
    try:
        link_columns = {row["name"] for row in conn.execute("PRAGMA table_info(links)")}
        click_columns = {row["name"] for row in conn.execute("PRAGMA table_info(clicks)")}
        assert {"password_hash", "max_clicks"} <= link_columns
        assert {"browser", "device", "referrer"} <= click_columns
        link = conn.execute("SELECT * FROM links WHERE code = 'old'").fetchone()
        assert link["url"] == "https://example.com/old"
        assert link["password_hash"] is None
        assert link["max_clicks"] is None
        assert conn.execute("SELECT COUNT(*) FROM clicks").fetchone()[0] == 1
    finally:
        conn.close()


def test_create_with_password_never_exposes_it(client):
    response = create_link(client, alias="guarded", password="supersecret")
    assert response.status_code == 201
    assert "supersecret" not in response.text
    assert "password" not in response.text.lower()

    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT password_hash FROM links WHERE code = 'guarded'"
        ).fetchone()
    finally:
        conn.close()
    assert row["password_hash"] is not None
    assert row["password_hash"] != "supersecret"
    assert row["password_hash"].startswith("scrypt$")
    assert app_module.verify_password("supersecret", row["password_hash"])
    assert not app_module.verify_password("wrong-secret", row["password_hash"])


@pytest.mark.parametrize("password", ["abc", "", "a" * 129])
def test_invalid_passwords_are_rejected(client, password):
    response = create_link(client, password=password)
    assert response.status_code == 422
    assert client.get("/api/links").json() == []


@pytest.mark.parametrize("password", ["abcd", "a" * 128])
def test_password_boundaries_are_allowed(client, password):
    assert create_link(client, password=password).status_code == 201


@pytest.mark.parametrize("max_clicks", [0, -1, 1000001])
def test_invalid_max_clicks_are_rejected(client, max_clicks):
    response = create_link(client, max_clicks=max_clicks)
    assert response.status_code == 422
    assert client.get("/api/links").json() == []


@pytest.mark.parametrize("max_clicks", [1, 1000000])
def test_max_clicks_boundaries_are_allowed(client, max_clicks):
    response = create_link(client, max_clicks=max_clicks)
    assert response.status_code == 201
    assert client.get("/api/links").json()[0]["max_clicks"] == max_clicks


def test_list_links_includes_password_flag_and_max_clicks(client):
    create_link(client, alias="plain")
    create_link(client, alias="secret", password="abcd", max_clicks=5)

    links = {link["code"]: link for link in client.get("/api/links").json()}
    assert links["plain"]["has_password"] is False
    assert links["plain"]["max_clicks"] is None
    assert links["secret"]["has_password"] is True
    assert links["secret"]["max_clicks"] == 5
    assert "password_hash" not in links["secret"]


def test_password_link_returns_form_without_counting_click(client):
    create_link(
        client,
        alias="secret-form",
        url="https://example.com/hidden-page",
        password="abcd",
    )

    response = client.get("/secret-form", follow_redirects=False)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert '<form method="post" action="">' in response.text
    assert '<label for="password">Parola</label>' in response.text
    assert 'type="password"' in response.text
    assert "secret-form" not in response.text
    assert "hidden-page" not in response.text
    assert client.get("/api/links/secret-form/stats").json()["total"] == 0


def test_password_form_wrong_password_returns_401_with_error(client):
    create_link(client, alias="wrong-pass", password="abcd", max_clicks=5)

    response = client.post(
        "/wrong-pass", data={"password": "nope"}, follow_redirects=False
    )
    assert response.status_code == 401
    assert '<form method="post" action="">' in response.text
    assert "Parola hatalı" in response.text
    assert client.get("/api/links/wrong-pass/stats").json()["total"] == 0


def test_password_form_correct_password_records_click_and_redirects(client):
    create_link(client, alias="right-pass", password="abcd")

    response = client.post(
        "/right-pass", data={"password": "abcd"}, follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == "https://example.com/page"
    assert client.get("/api/links/right-pass/stats").json()["total"] == 1


def test_post_on_passwordless_link_returns_405(client):
    create_link(client, alias="no-pass")
    response = client.post("/no-pass", data={"password": "abcd"})
    assert response.status_code == 405


def test_oversized_password_form_body_is_rejected(client):
    create_link(client, alias="big-body", password="abcd")
    response = client.post("/big-body", content=b"password=" + b"a" * 5000)
    assert response.status_code == 413
    assert client.get("/api/links/big-body/stats").json()["total"] == 0


def test_expired_password_link_rejects_post(client):
    create_link(client, alias="old-pass", password="abcd")
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    conn = db.connect()
    try:
        conn.execute("UPDATE links SET expires_at = ? WHERE code = 'old-pass'", (past,))
        conn.commit()
    finally:
        conn.close()

    assert client.get("/old-pass").status_code == 410
    response = client.post("/old-pass", data={"password": "abcd"})
    assert response.status_code == 410


def test_max_clicks_is_enforced_atomically(client):
    create_link(client, alias="limited", max_clicks=2)

    assert client.get("/limited", follow_redirects=False).status_code == 302
    assert client.get("/limited", follow_redirects=False).status_code == 302
    assert client.get("/limited", follow_redirects=False).status_code == 410

    stats = client.get("/api/links/limited/stats").json()
    assert stats["total"] == 2
    assert client.get("/api/links").json()[0]["clicks"] == 2


def test_max_clicks_hides_form_and_counts_only_successful_posts(client):
    create_link(client, alias="pw-limited", password="abcd", max_clicks=1)

    assert client.get("/pw-limited", follow_redirects=False).status_code == 200
    assert client.get("/api/links/pw-limited/stats").json()["total"] == 0
    assert (
        client.post("/pw-limited", data={"password": "bad"}, follow_redirects=False)
        .status_code
        == 401
    )
    assert (
        client.post("/pw-limited", data={"password": "abcd"}, follow_redirects=False)
        .status_code
        == 303
    )
    assert client.get("/pw-limited", follow_redirects=False).status_code == 410

    response = client.post("/pw-limited", data={"password": "abcd"})
    assert response.status_code == 410
    assert "<form" not in response.text
    assert client.get("/api/links/pw-limited/stats").json()["total"] == 1


@pytest.mark.parametrize(
    "user_agent,expected",
    [
        (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            ("Chrome", "Masaüstü"),
        ),
        (
            "Mozilla/5.0 (X11; Linux x86_64; rv:121.0) Gecko/20100101 Firefox/121.0",
            ("Firefox", "Masaüstü"),
        ),
        (
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
            "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
            "Mobile/15E148 Safari/604.1",
            ("Safari", "Mobil"),
        ),
        (
            "Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
            "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
            ("Safari", "Tablet"),
        ),
        (
            "Mozilla/5.0 (Linux; Android 13; SM-T500) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            ("Chrome", "Tablet"),
        ),
        (
            "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36",
            ("Chrome", "Mobil"),
        ),
        (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 Edg/120.0.0.0",
            ("Edge", "Masaüstü"),
        ),
        (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 OPR/105.0.0.0",
            ("Opera", "Masaüstü"),
        ),
        ("Googlebot/2.1 (+http://www.google.com/bot.html)", ("Diğer", "Bot")),
        ("curl/8.0", ("Diğer", "Masaüstü")),
    ],
)
def test_parse_user_agent(user_agent, expected):
    assert app_module.parse_user_agent(user_agent) == expected


@pytest.mark.parametrize(
    "referer,expected",
    [
        (None, "Doğrudan"),
        ("https://Ref.Example/path?q=1", "ref.example"),
        ("http://b.example:8080/x", "b.example"),
        ("not a url", "Doğrudan"),
        ("mailto:someone@example.com", "Doğrudan"),
    ],
)
def test_referrer_host(referer, expected):
    assert app_module.referrer_host(referer) == expected


def test_click_stores_browser_device_and_referrer_but_not_ip(client):
    create_link(client, alias="meta")
    client.get(
        "/meta",
        headers={
            "User-Agent": "Mozilla/5.0 Chrome/120.0.0.0 Safari/537.36",
            "Referer": "https://ref.example:8443/path",
            "X-Forwarded-For": "203.0.113.9",
        },
        follow_redirects=False,
    )

    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT browser, device, referrer FROM clicks WHERE code = 'meta'"
        ).fetchone()
        columns = {item["name"] for item in conn.execute("PRAGMA table_info(clicks)")}
    finally:
        conn.close()
    assert dict(row) == {
        "browser": "Chrome",
        "device": "Masaüstü",
        "referrer": "ref.example",
    }
    assert "ip" not in columns


def test_stats_breakdowns_group_browsers_devices_and_referrers(client):
    create_link(client, alias="mix")
    chrome_ua = "Mozilla/5.0 Chrome/120.0.0.0 Safari/537.36"
    firefox_ua = "Mozilla/5.0 Firefox/121.0"
    client.get(
        "/mix",
        headers={"User-Agent": chrome_ua, "Referer": "https://a.example/x"},
        follow_redirects=False,
    )
    client.get(
        "/mix",
        headers={"User-Agent": chrome_ua, "Referer": "https://a.example/y"},
        follow_redirects=False,
    )
    client.get("/mix", headers={"User-Agent": firefox_ua}, follow_redirects=False)

    stats = client.get("/api/links/mix/stats").json()
    assert stats["browsers"] == [
        {"name": "Chrome", "count": 2},
        {"name": "Firefox", "count": 1},
    ]
    assert stats["devices"] == [{"name": "Masaüstü", "count": 3}]
    assert stats["referrers"] == [
        {"name": "a.example", "count": 2},
        {"name": "Doğrudan", "count": 1},
    ]


def test_legacy_null_metadata_is_reported_as_unknown(client):
    create_link(client, alias="legacy")
    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO clicks (code, clicked_at) VALUES (?, ?)",
            ("legacy", datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
    finally:
        conn.close()

    stats = client.get("/api/links/legacy/stats").json()
    assert stats["browsers"] == [{"name": "Bilinmiyor", "count": 1}]
    assert stats["devices"] == [{"name": "Bilinmiyor", "count": 1}]
    assert stats["referrers"] == [{"name": "Bilinmiyor", "count": 1}]


def test_delete_link_removes_clicks(client):
    create_link(client, alias="gone")
    assert client.get("/gone", follow_redirects=False).status_code == 302

    response = client.delete("/api/links/gone")
    assert response.status_code == 204
    assert response.content == b""
    assert client.get("/gone", follow_redirects=False).status_code == 404
    assert client.get("/api/links/gone/stats").status_code == 404
    assert client.get("/api/links").json() == []

    conn = db.connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM clicks").fetchone()[0] == 0
    finally:
        conn.close()


def test_delete_missing_link_returns_404(client):
    assert client.delete("/api/links/missing").status_code == 404


def test_summary_empty(client):
    assert client.get("/api/summary").json() == {
        "total_links": 0,
        "total_clicks": 0,
        "today_clicks": 0,
        "top": None,
    }


def test_summary_counts_and_top_link(client):
    create_link(client, alias="top")
    create_link(client, alias="other")
    for _ in range(3):
        client.get("/top", follow_redirects=False)
    client.get("/other", follow_redirects=False)

    old_date = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO clicks (code, clicked_at) VALUES (?, ?)",
            ("other", f"{old_date}T12:00:00+00:00"),
        )
        conn.commit()
    finally:
        conn.close()

    body = client.get("/api/summary").json()
    assert body == {
        "total_links": 2,
        "total_clicks": 5,
        "today_clicks": 4,
        "top": {"code": "top", "clicks": 3},
    }


def test_click_limit_check_and_insert_use_single_statement(client):
    create_link(client, alias="atomic", max_clicks=1)
    conn = db.connect()
    try:
        request = app_module.Request(
            {
                "type": "http",
                "method": "GET",
                "path": "/atomic",
                "headers": [(b"user-agent", b"curl/8.0")],
            }
        )
        assert app_module.record_click(conn, "atomic", request) is True
        assert app_module.record_click(conn, "atomic", request) is False
        count = conn.execute(
            "SELECT COUNT(*) FROM clicks WHERE code = 'atomic'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert count == 1


def test_pages_stats_and_html_errors(client):
    client.post("/api/links", json={"url": "https://example.com", "alias": "abc"})
    client.get("/abc", follow_redirects=False)
    for path in ("/", "/linkler", "/istatistik"):
        assert client.get(path).headers["content-type"].startswith("text/html")
    assert client.get("/api/stats").json()["total"] == 1
    missing = client.get("/yokboyle")
    assert missing.status_code == 404 and "text/html" in missing.headers["content-type"]
    assert client.get("/api/links/yok/stats").json()["detail"]
    for reserved in ("linkler", "istatistik"):
        body = {"url": "https://example.com", "alias": reserved}
        assert client.post("/api/links", json=body).status_code == 422
