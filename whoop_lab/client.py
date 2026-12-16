"""WHOOP Developer API v2 istemcisi ve senkronizasyon."""

from __future__ import annotations

import datetime as dt
import json
import time
from collections import deque

import httpx

from . import auth, config, store

COLLECTIONS = {
    "cycle": "/cycle",
    "recovery": "/recovery",
    "sleep": "/activity/sleep",
    "workout": "/activity/workout",
}


# WHOOP limitleri: dakikada 100, günde 10.000 istek. Payı bırakıp dakikada en fazla 90 istek atıyoruz.
MAX_PER_MINUTE = 90


class WhoopClient:
    def __init__(self, token_provider=auth.access_token, max_per_minute: int = MAX_PER_MINUTE,
                 sleep=time.sleep, clock=time.monotonic):
        self._token_provider = token_provider
        self._http = httpx.Client(base_url=config.API_BASE, timeout=30)
        self._max = max_per_minute
        self._sleep = sleep
        self._clock = clock
        self._sent: deque[float] = deque()
        self.requests_made = 0

    def _throttle(self) -> None:
        if not self._max:
            return
        now = self._clock()
        while self._sent and now - self._sent[0] >= 60:
            self._sent.popleft()
        if len(self._sent) >= self._max:
            self._sleep(60 - (now - self._sent[0]) + 0.1)
            now = self._clock()
            while self._sent and now - self._sent[0] >= 60:
                self._sent.popleft()
        self._sent.append(now)

    def _get(self, path: str, params: dict | None = None) -> dict:
        for attempt in range(6):
            self._throttle()
            headers = {
                "Authorization": f"Bearer {self._token_provider()}",
                "User-Agent": config.USER_AGENT,
            }
            resp = self._http.get(path, params=params, headers=headers)
            self.requests_made += 1
            if resp.status_code == 429:
                try:
                    wait = float(resp.headers.get("Retry-After", ""))
                except ValueError:
                    wait = min(60.0, 5.0 * 2 ** attempt)
                self._sleep(wait)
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
    return {"baslangic": start.date().isoformat(), "cekilen_kayit": counts,
            "api_istegi": client.requests_made,
            "not": "WHOOP limiti: dakikada 100, günde 10.000 istek. whoop-lab dakikada en fazla 90 istek atar."}
