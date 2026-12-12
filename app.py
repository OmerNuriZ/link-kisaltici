import hashlib
import hmac
import html
import io
import re
import secrets
import sqlite3
import string
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Generator, Optional
from urllib.parse import parse_qs, urlsplit

import qrcode
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, field_validator
from starlette.exceptions import HTTPException as StarletteHTTPException

import db

ALIAS_RE = re.compile(r"[A-Za-z0-9_-]{3,32}")
FORBIDDEN_ALIASES = {"api", "static", "linkler", "istatistik"}
CODE_ALPHABET = string.ascii_letters + string.digits
STATIC_DIR = Path(__file__).with_name("static")

SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
MAX_FORM_BYTES = 4096

app = FastAPI(title="Link Kısaltıcı")
db.init_db()


@app.exception_handler(StarletteHTTPException)
async def html_errors(request: Request, exc: StarletteHTTPException):
    """API JSON döner; tarayıcıda açılan adresler okunur bir sayfa alır."""
    if request.url.path.startswith(("/api", "/static")):
        return await http_exception_handler(request, exc)
    message = "Bu adreste bir link yok." if exc.status_code == 404 else str(exc.detail)
    page = (
        '<!doctype html><html lang="tr"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{exc.status_code}</title>"
        '<link rel="icon" href="/static/favicon.svg"><link rel="stylesheet" href="/static/style.css"></head><body>'
        f'<main class="wrap error-page"><h1>{exc.status_code}</h1><p>{html.escape(message)}</p>'
        '<a class="secondary" href="/">Ana sayfaya dön</a></main></body></html>'
    )
    return HTMLResponse(page, status_code=exc.status_code, headers=exc.headers)

app.mount(
    "/static",
    StaticFiles(directory=str(STATIC_DIR), check_dir=False),
    name="static",
)


class LinkCreate(BaseModel):
    url: str
    alias: Optional[str] = None
    expires_days: Optional[int] = None
    password: Optional[Any] = None
    max_clicks: Optional[int] = None

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        if len(value) > 2048:
            raise ValueError("URL en fazla 2048 karakter olabilir")
        try:
            parsed = urlsplit(value)
        except ValueError as exc:
            raise ValueError("Geçersiz URL") from exc
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("URL yalnızca http veya https olmalı ve host içermeli")
        return value

    @field_validator("alias")
    @classmethod
    def validate_alias(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return value
        if not ALIAS_RE.fullmatch(value):
            raise ValueError("Alias 3-32 karakter olmalı; harf, rakam, _ ve - kullanılabilir")
        if value in FORBIDDEN_ALIASES:
            raise ValueError("Bu alias kullanılamaz")
        return value

    @field_validator("expires_days")
    @classmethod
    def validate_expires_days(cls, value: Optional[int]) -> Optional[int]:
        if value is not None and not 1 <= value <= 3650:
            raise ValueError("expires_days 1-3650 arasında olmalı")
        return value

    @field_validator("max_clicks")
    @classmethod
    def validate_max_clicks(cls, value: Optional[int]) -> Optional[int]:
        if value is not None and not 1 <= value <= 1000000:
            raise ValueError("max_clicks 1-1000000 arasında olmalı")
        return value


def get_conn() -> Generator[sqlite3.Connection, None, None]:
    conn = db.connect()
    try:
        yield conn
    finally:
        conn.close()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def short_url_for(request: Request, code: str) -> str:
    return str(request.base_url).rstrip("/") + "/" + code


def is_expired(expires_at: Optional[str]) -> bool:
    if not expires_at:
        return False
    try:
        expires = datetime.fromisoformat(expires_at)
    except (TypeError, ValueError):
        return False
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return expires <= utc_now()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    )
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: Optional[str]) -> bool:
    if not stored:
        return False
    try:
        scheme, salt_hex, digest_hex = stored.split("$", 2)
        if scheme != "scrypt":
            return False
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=SCRYPT_N,
            r=SCRYPT_R,
            p=SCRYPT_P,
            dklen=SCRYPT_DKLEN,
        )
    except (ValueError, UnicodeError):
        return False
    return hmac.compare_digest(actual, expected)


PASSWORD_FORM = """<!doctype html>
<html lang="tr">
<head><meta charset="utf-8"><title>Parola gerekli</title></head>
<body>
<h1>Bu link parola ile korunuyor</h1>
{error}
<form method="post" action="">
  <label for="password">Parola</label>
  <input id="password" name="password" type="password" maxlength="128" required>
  <button type="submit">Gir</button>
</form>
</body>
</html>
"""


def password_form(status_code: int = 200, error: bool = False) -> HTMLResponse:
    error_html = '<p role="alert">Parola hatalı. Lütfen tekrar deneyin.</p>' if error else ""
    return HTMLResponse(
        PASSWORD_FORM.format(error=error_html), status_code=status_code
    )


def parse_user_agent(user_agent: Optional[str]) -> tuple[str, str]:
    ua = (user_agent or "").lower()
    if "bot" in ua or "crawler" in ua or "spider" in ua:
        device = "Bot"
    elif "ipad" in ua or "tablet" in ua or ("android" in ua and "mobile" not in ua):
        device = "Tablet"
    elif "mobi" in ua or "iphone" in ua or "android" in ua:
        device = "Mobil"
    else:
        device = "Masaüstü"

    if "edg" in ua or "edge" in ua:
        browser = "Edge"
    elif "opr" in ua or "opera" in ua:
        browser = "Opera"
    elif "chrome" in ua or "crios" in ua:
        browser = "Chrome"
    elif "firefox" in ua or "fxios" in ua:
        browser = "Firefox"
    elif "safari" in ua:
        browser = "Safari"
    else:
        browser = "Diğer"
    return browser, device


def referrer_host(referer: Optional[str]) -> str:
    if not referer:
        return "Doğrudan"
    try:
        host = urlsplit(referer).hostname
    except ValueError:
        host = None
    return host or "Doğrudan"


ATOMIC_CLICK_SQL = """
INSERT INTO clicks (code, clicked_at, browser, device, referrer)
SELECT ?, ?, ?, ?, ?
WHERE (SELECT max_clicks FROM links WHERE code = ?) IS NULL
   OR (SELECT COUNT(*) FROM clicks WHERE code = ?) < (SELECT max_clicks FROM links WHERE code = ?)
"""


def record_click(conn: sqlite3.Connection, code: str, request: Request) -> bool:
    browser, device = parse_user_agent(request.headers.get("user-agent"))
    referrer = referrer_host(request.headers.get("referer"))
    cursor = conn.execute(
        ATOMIC_CLICK_SQL,
        (code, utc_now().isoformat(), browser, device, referrer, code, code, code),
    )
    conn.commit()
    return cursor.rowcount == 1


def limit_reached(
    conn: sqlite3.Connection, max_clicks: Optional[int], code: str
) -> bool:
    if max_clicks is None:
        return False
    count = conn.execute(
        "SELECT COUNT(*) FROM clicks WHERE code = ?", (code,)
    ).fetchone()[0]
    return count >= max_clicks


@app.post("/api/links", status_code=201)
def create_link(
    payload: LinkCreate,
    request: Request,
    conn: sqlite3.Connection = Depends(get_conn),
):
    now = utc_now()
    created_at = now.isoformat()
    expires_at = (
        (now + timedelta(days=payload.expires_days)).isoformat()
        if payload.expires_days is not None
        else None
    )
    password = payload.password
    if password is not None and (
        not isinstance(password, str) or not 4 <= len(password) <= 128
    ):
        raise HTTPException(status_code=422, detail="Parola 4-128 karakter olmalı")
    password_hash = hash_password(password) if password is not None else None
    values = (
        payload.url,
        created_at,
        expires_at,
        password_hash,
        payload.max_clicks,
    )

    if payload.alias is not None:
        code = payload.alias
        try:
            conn.execute(
                "INSERT INTO links (code, url, created_at, expires_at, password_hash, max_clicks)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (code, *values),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()
            raise HTTPException(status_code=409, detail="Alias zaten kullanımda")
    else:
        while True:
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
            if code in FORBIDDEN_ALIASES:
                continue
            try:
                conn.execute(
                    "INSERT INTO links (code, url, created_at, expires_at, password_hash, max_clicks)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (code, *values),
                )
                conn.commit()
                break
            except sqlite3.IntegrityError:
                conn.rollback()

    return {
        "code": code,
        "short_url": short_url_for(request, code),
        "url": payload.url,
        "expires_at": expires_at,
    }


@app.get("/api/links")
def list_links(conn: sqlite3.Connection = Depends(get_conn)):
    rows = conn.execute(
        """
        SELECT l.code, l.url, l.created_at, l.expires_at, COUNT(c.id) AS clicks,
               l.max_clicks,
               CASE WHEN l.password_hash IS NULL THEN 0 ELSE 1 END AS has_password
        FROM links AS l
        LEFT JOIN clicks AS c ON c.code = l.code
        GROUP BY l.code
        ORDER BY l.created_at DESC, l.code DESC
        """
    ).fetchall()
    return [{**dict(row), "has_password": bool(row["has_password"])} for row in rows]


def click_stats(conn: sqlite3.Connection, code: Optional[str] = None) -> dict:
    """Tek linkin (code verilirse) veya tüm linklerin tıklama dökümü."""
    where, args = ("WHERE code = ?", (code,)) if code is not None else ("", ())

    def grouped(column: str, fallback: str = "Bilinmiyor") -> list:
        rows = conn.execute(
            f"SELECT COALESCE({column}, '{fallback}') AS name, COUNT(*) AS count "
            f"FROM clicks {where} GROUP BY name ORDER BY count DESC, name",
            args,
        ).fetchall()
        return [dict(row) for row in rows]

    daily = conn.execute(
        f"SELECT substr(clicked_at, 1, 10) AS date, COUNT(*) AS count "
        f"FROM clicks {where} GROUP BY date ORDER BY date",
        args,
    ).fetchall()
    return {
        "total": sum(row["count"] for row in daily),
        "daily": [dict(row) for row in daily],
        "browsers": grouped("browser"),
        "devices": grouped("device"),
        "referrers": grouped("referrer"),
    }


@app.get("/api/stats")
def all_stats(conn: sqlite3.Connection = Depends(get_conn)):
    return click_stats(conn)


@app.get("/api/links/{code}/stats")
def link_stats(code: str, conn: sqlite3.Connection = Depends(get_conn)):
    if conn.execute("SELECT 1 FROM links WHERE code = ?", (code,)).fetchone() is None:
        raise HTTPException(status_code=404, detail="Link bulunamadı")
    return {"code": code, **click_stats(conn, code)}


@app.get("/api/links/{code}/qr")
def link_qr(
    code: str,
    request: Request,
    conn: sqlite3.Connection = Depends(get_conn),
):
    if conn.execute("SELECT 1 FROM links WHERE code = ?", (code,)).fetchone() is None:
        raise HTTPException(status_code=404, detail="Link bulunamadı")

    image = qrcode.make(short_url_for(request, code))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return Response(content=buffer.getvalue(), media_type="image/png")


@app.delete("/api/links/{code}", status_code=204)
def delete_link(code: str, conn: sqlite3.Connection = Depends(get_conn)):
    if conn.execute("SELECT 1 FROM links WHERE code = ?", (code,)).fetchone() is None:
        raise HTTPException(status_code=404, detail="Link bulunamadı")
    conn.execute("DELETE FROM clicks WHERE code = ?", (code,))
    conn.execute("DELETE FROM links WHERE code = ?", (code,))
    conn.commit()
    return Response(status_code=204)


@app.get("/api/summary")
def summary(conn: sqlite3.Connection = Depends(get_conn)):
    total_links = conn.execute("SELECT COUNT(*) FROM links").fetchone()[0]
    total_clicks = conn.execute("SELECT COUNT(*) FROM clicks").fetchone()[0]
    today = utc_now().date().isoformat()
    today_clicks = conn.execute(
        "SELECT COUNT(*) FROM clicks WHERE substr(clicked_at, 1, 10) = ?", (today,)
    ).fetchone()[0]
    top = conn.execute(
        """
        SELECT code, COUNT(*) AS clicks
        FROM clicks
        GROUP BY code
        ORDER BY clicks DESC, code ASC
        LIMIT 1
        """
    ).fetchone()
    return {
        "total_links": total_links,
        "total_clicks": total_clicks,
        "today_clicks": today_clicks,
        "top": {"code": top["code"], "clicks": top["clicks"]} if top else None,
    }


def page(name: str) -> FileResponse:
    path = STATIC_DIR / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Sayfa bulunamadı")
    return FileResponse(path)


@app.get("/")
def index():
    return page("index.html")


@app.get("/linkler")
def links_page():
    return page("links.html")


@app.get("/istatistik")
def stats_page():
    return page("stats.html")


@app.get("/{code}")
def redirect_link(
    code: str,
    request: Request,
    conn: sqlite3.Connection = Depends(get_conn),
):
    row = conn.execute(
        "SELECT url, expires_at, password_hash, max_clicks FROM links WHERE code = ?",
        (code,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Link bulunamadı")
    if is_expired(row["expires_at"]):
        raise HTTPException(status_code=410, detail="Link süresi dolmuş")
    if limit_reached(conn, row["max_clicks"], code):
        raise HTTPException(status_code=410, detail="Tıklama sınırı doldu")
    if row["password_hash"] is not None:
        return password_form()

    if not record_click(conn, code, request):
        raise HTTPException(status_code=410, detail="Tıklama sınırı doldu")
    return RedirectResponse(url=row["url"], status_code=302)


@app.post("/{code}")
async def submit_password(
    code: str,
    request: Request,
    conn: sqlite3.Connection = Depends(get_conn),
):
    row = conn.execute(
        "SELECT url, expires_at, password_hash, max_clicks FROM links WHERE code = ?",
        (code,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Link bulunamadı")
    if is_expired(row["expires_at"]):
        raise HTTPException(status_code=410, detail="Link süresi dolmuş")
    if row["password_hash"] is None:
        raise HTTPException(status_code=405, detail="Bu link parola ile korunmuyor")
    if limit_reached(conn, row["max_clicks"], code):
        raise HTTPException(status_code=410, detail="Tıklama sınırı doldu")

    content_length = request.headers.get("content-length", "")
    if content_length.isdigit() and int(content_length) > MAX_FORM_BYTES:
        raise HTTPException(status_code=413, detail="Form gövdesi çok büyük")
    body = await request.body()
    if len(body) > MAX_FORM_BYTES:
        raise HTTPException(status_code=413, detail="Form gövdesi çok büyük")

    values = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
    password = values.get("password", [""])[0]
    if not verify_password(password, row["password_hash"]):
        return password_form(status_code=401, error=True)

    if not record_click(conn, code, request):
        raise HTTPException(status_code=410, detail="Tıklama sınırı doldu")
    return RedirectResponse(url=row["url"], status_code=303)
