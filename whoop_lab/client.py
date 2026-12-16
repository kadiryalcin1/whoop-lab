"""WHOOP Developer API v2 istemcisi ve senkronizasyon."""

from __future__ import annotations

import datetime as dt
import json
import time

import httpx

from . import auth, config, store

COLLECTIONS = {
    "cycle": "/cycle",
    "recovery": "/recovery",
    "sleep": "/activity/sleep",
    "workout": "/activity/workout",
}


class WhoopClient:
    def __init__(self, token_provider=auth.access_token):
        self._token_provider = token_provider
        self._http = httpx.Client(base_url=config.API_BASE, timeout=30)

    def _get(self, path: str, params: dict | None = None) -> dict:
        for attempt in range(5):
            headers = {
                "Authorization": f"Bearer {self._token_provider()}",
                "User-Agent": config.USER_AGENT,
            }
            resp = self._http.get(path, params=params, headers=headers)
            if resp.status_code == 429:
                time.sleep(float(resp.headers.get("Retry-After", 2 ** attempt)))
                continue
            if resp.status_code == 401 and attempt == 0:
                tok = auth.load_token()
                if tok:
                    auth.refresh(tok)
                continue
            resp.raise_for_status()
            return resp.json()
        raise RuntimeError(f"WHOOP API isteği tekrar tekrar başarısız oldu: {path}")

    def collection(self, kind: str, start: dt.datetime, end: dt.datetime | None = None) -> list[dict]:
        params = {"limit": 25, "start": start.strftime("%Y-%m-%dT%H:%M:%S.000Z")}
        if end:
            params["end"] = end.strftime("%Y-%m-%dT%H:%M:%S.000Z")
        out: list[dict] = []
        while True:
            data = self._get(COLLECTIONS[kind], params)
            out.extend(data.get("records", []))
            nxt = data.get("next_token")
            if not nxt:
                return out
            params["nextToken"] = nxt

    def profile(self) -> dict:
        return {**self._get("/user/profile/basic"), **self._get("/user/measurement/body")}


def sync(days: int | None = None, client: WhoopClient | None = None) -> dict:
    """Yeni kayıtları çeker. İlk senkronizasyonda `days` (varsayılan 730) gün geriye gider;
    sonrakilerde son senkrondan 7 gün öncesinden başlar (WHOOP geç skorlayabiliyor)."""
    if config.demo_mode():
        from . import demo

        return demo.ensure_demo_data()
    client = client or WhoopClient()
    now = dt.datetime.now(dt.timezone.utc)
    last = store.get_meta("last_sync")
    if days is not None:
        start = now - dt.timedelta(days=days)
    elif last:
        start = dt.datetime.fromisoformat(last) - dt.timedelta(days=7)
    else:
        start = now - dt.timedelta(days=730)
    counts = {}
    for kind in COLLECTIONS:
        counts[kind] = store.upsert(kind, client.collection(kind, start))
    store.set_meta("last_sync", now.isoformat())
    try:
        store.set_meta("profile", json.dumps(client.profile()))
    except Exception:  # profil isteğe bağlı
        pass
    return {"baslangic": start.date().isoformat(), "cekilen_kayit": counts}
