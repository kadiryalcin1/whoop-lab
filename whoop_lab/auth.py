"""WHOOP OAuth 2.0: tarayıcıyla giriş, token saklama ve yenileme."""

from __future__ import annotations

import json
import os
import secrets
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx

from . import config


def _save(token: dict) -> dict:
    token = dict(token)
    token["expires_at"] = time.time() + int(token.get("expires_in", 3600)) - 60
    path = config.token_path()
    path.write_text(json.dumps(token, indent=2))
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return token


def load_token() -> dict | None:
    path = config.token_path()
    if not path.exists():
        return None
    return json.loads(path.read_text())


def _token_request(data: dict) -> dict:
    cid, secret = config.client_credentials()
    resp = httpx.post(
        config.TOKEN_URL,
        data={**data, "client_id": cid, "client_secret": secret},
        headers={"User-Agent": config.USER_AGENT},
        timeout=30,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Token isteği başarısız ({resp.status_code}): {resp.text[:300]}")
    return resp.json()


def refresh(token: dict) -> dict:
    if not token.get("refresh_token"):
        raise RuntimeError("Refresh token yok; `whoop-lab login` ile yeniden giriş yap.")
    new = _token_request(
        {"grant_type": "refresh_token", "refresh_token": token["refresh_token"], "scope": "offline"}
    )
    return _save(new)


def access_token() -> str:
    token = load_token()
    if not token:
        raise RuntimeError("Henüz WHOOP'a giriş yapılmadı. Terminalde `whoop-lab login` çalıştır.")
    if time.time() >= token.get("expires_at", 0):
        token = refresh(token)
    return token["access_token"]


def login(open_browser: bool = True, timeout_s: int = 300) -> dict:
    """Yerel bir callback sunucusu açar, tarayıcıda WHOOP girişini başlatır, kodu token'a çevirir."""
    cid, _ = config.client_credentials()
    redirect = config.redirect_uri()
    parsed = urllib.parse.urlparse(redirect)
    state = secrets.token_urlsafe(16)
    result: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if urllib.parse.urlparse(self.path).path != parsed.path:
                self.send_response(404)
                self.end_headers()
                return
            if q.get("state", [""])[0] != state:
                result["error"] = "state uyuşmuyor"
            elif "error" in q:
                result["error"] = q["error"][0]
            else:
                result["code"] = q.get("code", [""])[0]
            ok = "code" in result
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            msg = "Giriş tamam, bu sekmeyi kapatabilirsin." if ok else f"Hata: {result.get('error')}"
            self.wfile.write(f"<h2>whoop-lab</h2><p>{msg}</p>".encode())

        def log_message(self, *args):
            pass

    server = HTTPServer((parsed.hostname or "localhost", parsed.port or 80), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    url = config.AUTH_URL + "?" + urllib.parse.urlencode(
        {
            "response_type": "code",
            "client_id": cid,
            "redirect_uri": redirect,
            "scope": config.SCOPES,
            "state": state,
        }
    )
    print("Tarayıcıda WHOOP girişi açılıyor. Açılmazsa bu adresi kopyala:\n" + url)
    if open_browser:
        webbrowser.open(url)

    deadline = time.time() + timeout_s
    while not result and time.time() < deadline:
        time.sleep(0.3)
    server.shutdown()

    if "code" not in result:
        raise RuntimeError(f"Giriş tamamlanamadı: {result.get('error', 'zaman aşımı')}")
    token = _token_request(
        {"grant_type": "authorization_code", "code": result["code"], "redirect_uri": redirect}
    )
    return _save(token)
