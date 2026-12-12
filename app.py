import io
import re
import secrets
import sqlite3
import string
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Generator, Optional
from urllib.parse import urlsplit

import qrcode
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, field_validator

import db

ALIAS_RE = re.compile(r"[A-Za-z0-9_-]{3,32}")
FORBIDDEN_ALIASES = {"api", "static"}
CODE_ALPHABET = string.ascii_letters + string.digits
STATIC_DIR = Path(__file__).with_name("static")

app = FastAPI(title="Link Kısaltıcı")
db.init_db()

app.mount(
    "/static",
    StaticFiles(directory=str(STATIC_DIR), check_dir=False),
    name="static",
)


class LinkCreate(BaseModel):
    url: str
    alias: Optional[str] = None
    expires_days: Optional[int] = None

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

    if payload.alias is not None:
        code = payload.alias
        try:
            conn.execute(
                "INSERT INTO links (code, url, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (code, payload.url, created_at, expires_at),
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
                    "INSERT INTO links (code, url, created_at, expires_at) VALUES (?, ?, ?, ?)",
                    (code, payload.url, created_at, expires_at),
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
        SELECT l.code, l.url, l.created_at, l.expires_at, COUNT(c.id) AS clicks
        FROM links AS l
        LEFT JOIN clicks AS c ON c.code = l.code
        GROUP BY l.code
        ORDER BY l.created_at DESC, l.code DESC
        """
    ).fetchall()
    return [dict(row) for row in rows]


@app.get("/api/links/{code}/stats")
def link_stats(code: str, conn: sqlite3.Connection = Depends(get_conn)):
    if conn.execute("SELECT 1 FROM links WHERE code = ?", (code,)).fetchone() is None:
        raise HTTPException(status_code=404, detail="Link bulunamadı")

    total = conn.execute(
        "SELECT COUNT(*) FROM clicks WHERE code = ?", (code,)
    ).fetchone()[0]
    daily = conn.execute(
        """
        SELECT substr(clicked_at, 1, 10) AS date, COUNT(*) AS count
        FROM clicks
        WHERE code = ?
        GROUP BY date
        ORDER BY date
        """,
        (code,),
    ).fetchall()
    return {"code": code, "total": total, "daily": [dict(row) for row in daily]}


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


@app.get("/")
def index():
    index_file = STATIC_DIR / "index.html"
    if not index_file.is_file():
        raise HTTPException(status_code=404, detail="index.html bulunamadı")
    return FileResponse(index_file)


@app.get("/{code}")
def redirect_link(code: str, conn: sqlite3.Connection = Depends(get_conn)):
    row = conn.execute(
        "SELECT url, expires_at FROM links WHERE code = ?", (code,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Link bulunamadı")
    if is_expired(row["expires_at"]):
        raise HTTPException(status_code=410, detail="Link süresi dolmuş")

    conn.execute(
        "INSERT INTO clicks (code, clicked_at) VALUES (?, ?)",
        (code, utc_now().isoformat()),
    )
    conn.commit()
    return RedirectResponse(url=row["url"], status_code=302)
