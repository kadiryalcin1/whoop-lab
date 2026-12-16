"""Ayarlar ve dosya yolları.

Ortam değişkenleri:
  WHOOP_CLIENT_ID, WHOOP_CLIENT_SECRET  WHOOP geliştirici uygulamanın anahtarları
  WHOOP_REDIRECT_URI                    varsayılan http://localhost:8765/callback
  WHOOP_LAB_HOME                        veri klasörü (varsayılan ~/.whoop-lab)
  WHOOP_LAB_DEMO=1                      gerçek hesap yerine sentetik demo verisi
"""

from __future__ import annotations

import os
from pathlib import Path

API_BASE = "https://api.prod.whoop.com/developer/v2"
AUTH_URL = "https://api.prod.whoop.com/oauth/oauth2/auth"
TOKEN_URL = "https://api.prod.whoop.com/oauth/oauth2/token"
SCOPES = "offline read:recovery read:cycles read:workout read:sleep read:profile read:body_measurement"
USER_AGENT = "whoop-lab/0.1 (+personal MCP server)"


def home() -> Path:
    p = Path(os.environ.get("WHOOP_LAB_HOME", Path.home() / ".whoop-lab")).expanduser()
    p.mkdir(parents=True, exist_ok=True)
    return p


def demo_mode() -> bool:
    return os.environ.get("WHOOP_LAB_DEMO", "").strip().lower() in {"1", "true", "yes", "evet"}


def db_path() -> Path:
    return home() / ("demo.db" if demo_mode() else "whoop.db")


def token_path() -> Path:
    return home() / "token.json"


def output_dir() -> Path:
    p = home() / "cikti"
    p.mkdir(parents=True, exist_ok=True)
    return p


def client_credentials() -> tuple[str, str]:
    cid = os.environ.get("WHOOP_CLIENT_ID", "").strip()
    secret = os.environ.get("WHOOP_CLIENT_SECRET", "").strip()
    if not cid or not secret:
        raise RuntimeError(
            "WHOOP_CLIENT_ID ve WHOOP_CLIENT_SECRET ortam değişkenleri tanımlı değil. "
            "developer.whoop.com üzerinde bir uygulama oluşturup bu değerleri ayarla "
            "(ya da denemek için WHOOP_LAB_DEMO=1 kullan)."
        )
    return cid, secret


def redirect_uri() -> str:
    return os.environ.get("WHOOP_REDIRECT_URI", "http://localhost:8765/callback")
