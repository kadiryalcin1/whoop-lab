import asyncio
import datetime as dt

import httpx
import pytest

END = dt.date(2026, 12, 15)


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WHOOP_LAB_HOME", str(tmp_path))
    monkeypatch.setenv("WHOOP_LAB_DEMO", "1")


def _rows(extra=None):
    from whoop_lab import daily, demo

    data = demo.generate(end=END, extra_effects=extra)
    return daily.build(data["sleep"], data["recovery"], data["cycle"], data["workout"])


def test_daily_table_shape():
    rows = _rows()
    assert len(rows) >= 400
    r = rows[-1]
    for k in ("recovery", "hrv", "rhr", "sleep_h", "day_strain", "prev_strain", "bedtime"):
        assert r.get(k) is not None, k
    ram = [x for x in rows if "2026-02-20" <= x["date"] <= "2026-03-18"]
    assert all(x["sleep_episodes"] == 2 for x in ram)
    assert all(x["total_sleep_h"] > x["sleep_h"] for x in ram)


def test_experiment_detects_real_effect():
    from whoop_lab import experiments

    exp = experiments.create(template="ekran", metric="hrv", days=40,
                             start_date=(END - dt.timedelta(days=60)).isoformat(), seed=3)
    arms = {s["date"]: s["arm"] for s in exp["schedule"]}
    rows = _rows(lambda eve: {"hrv_mult": 1.15} if arms.get(eve.isoformat()) == "A" else {})
    res = experiments.analyze(exp["id"], rows)
    hrv = res["sonuclar"]["hrv"]
    assert hrv["duzeltilmis_fark"] > 4
    assert hrv["guven_araligi_90"][0] > 0
    assert hrv["p_degeri"] < 0.05
    assert "ana_sonuc" in res


def test_experiment_null_effect_not_overclaimed():
    from whoop_lab import experiments

    claims = 0
    rows = _rows()
    for seed in range(6):
        exp = experiments.create(template="kafein", days=28,
                                 start_date=(END - dt.timedelta(days=200 - seed * 25)).isoformat(), seed=seed)
        res = experiments.analyze(exp["id"], rows)
        claims += res["sonuclar"]["hrv"]["p_degeri"] < 0.05
    assert claims <= 1


def test_washout_and_adherence_log():
    from whoop_lab import experiments

    exp = experiments.create(template="magnezyum", start_date=(END - dt.timedelta(days=70)).isoformat(), seed=1)
    assert exp["block_days"] == 7 and len(exp["schedule"]) == 56
    experiments.log(exp["id"], exp["schedule"][3]["date"], False, "unuttum")
    res = experiments.analyze(exp["id"], _rows())
    assert res["uyulmayan_gun"] == 1
    assert res["analize_giren_gece"] <= 56 - 8 * 2 - 1


def test_tonight():
    from whoop_lab import experiments

    exp = experiments.create(template="alkol", start_date="2030-01-01", seed=5)
    t = experiments.tonight("2030-01-01")
    assert t and t[0]["deney_id"] == exp["id"] and t[0]["grup"] in ("MÜDAHALE", "KONTROL")


def test_compare_dates_finds_alcohol():
    from whoop_lab import demo, experiments

    days = [END - dt.timedelta(days=i) for i in range(1, 300)]
    alcohol = [d.isoformat() for d in days if demo.demo_alcohol(d)]
    res = experiments.compare_dates(alcohol, "hrv", _rows())
    assert res["duzeltilmis_fark"] < -4 and res["guven_araligi_90"][1] < 0


def test_calendar_correlation():
    from whoop_lab import demo, insights

    days = [END - dt.timedelta(days=i) for i in range(1, 200)]
    vals = {d.isoformat(): demo.demo_meeting_hours(d) for d in days if d.weekday() < 5}
    res = insights.correlate_daily_values(vals, "toplantı saati", _rows())
    hrv = res["metrikler"]["hrv"]
    assert hrv["rho"] < 0 and hrv["p_degeri"] < 0.05
    assert -2.5 < hrv["birim_basina_etki_strain_duzeltilmis"] < -0.3


def test_weather():
    from whoop_lab import insights

    rows = _rows()
    res = insights.weather_sleep_analysis(rows=rows)
    c = res["sicaklik_korelasyonlari"]["sleep_eff"]
    assert c["rho"] < -0.1 and c["p_degeri"] < 0.05
    bins = {b["aralik"]: b for b in res["sicaklik_araliklarina_gore"]}
    assert bins["24-27°C"]["sleep_eff"] < bins["15-18°C"]["sleep_eff"]


def test_ramadan():
    from whoop_lab import insights

    res = insights.ramadan_report(2026, rows=_rows())
    k = res["karsilastirma"]
    assert k["hrv"]["degisim"] < -2
    assert k["sleep_episodes"]["ramazan"] == 2
    assert res["haftalik_seyir"][-1]["hrv"] > res["haftalik_seyir"][0]["hrv"]
    assert any("Adaptasyon" in b for b in res["bulgular"])


def test_trend_and_wrapped(tmp_path):
    from whoop_lab import insights, wrapped

    rows = _rows()
    t = insights.trend_report(90, rows)
    assert t["gun_sayisi"] == 90 and "hrv" in t["son7_vs_kisisel_baz"]
    out = wrapped.generate("yil", 2026, rows)
    html = open(out["dosya"], encoding="utf-8").read()
    assert html.count('class="card"') == 6 and "Wrapped" in html
    assert out["ozet"]["yesil"] + out["ozet"]["sari"] + out["ozet"]["kirmizi"] > 300


def test_client_pagination_and_sync(monkeypatch):
    monkeypatch.delenv("WHOOP_LAB_DEMO")
    from whoop_lab import client, demo, store

    data = demo.generate(end=END, days=60)
    seen = []

    def handler(req: httpx.Request):
        seen.append(req)
        assert req.headers["authorization"] == "Bearer TEST"
        assert "whoop-lab" in req.headers["user-agent"]
        kind = {"/developer/v2/cycle": "cycle", "/developer/v2/recovery": "recovery",
                "/developer/v2/activity/sleep": "sleep", "/developer/v2/activity/workout": "workout"}.get(req.url.path)
        if kind is None:
            return httpx.Response(200, json={"first_name": "Test", "height_meter": 1.8})
        recs = data[kind]
        page = int(req.url.params.get("nextToken", "0"))
        chunk = recs[page * 25:(page + 1) * 25]
        nxt = str(page + 1) if (page + 1) * 25 < len(recs) else None
        return httpx.Response(200, json={"records": chunk, "next_token": nxt})

    c = client.WhoopClient(token_provider=lambda: "TEST", max_per_minute=0)
    c._http = httpx.Client(base_url="https://api.prod.whoop.com/developer/v2", transport=httpx.MockTransport(handler))
    res = client.sync(client=c)
    assert res["cekilen_kayit"]["sleep"] == len(data["sleep"])
    assert store.count("recovery") == 60
    assert any(r.url.params.get("limit") == "25" for r in seen)


def test_mcp_tools_registered():
    from whoop_lab.server import mcp

    names = {t.name for t in asyncio.run(mcp.list_tools())}
    expected = {"status", "sync", "daily_data", "trend_report", "create_experiment", "tonight",
                "log_experiment_day", "analyze_experiment", "compare_dates", "correlate_daily_values",
                "weather_sleep_analysis", "ramadan_report", "generate_wrapped", "list_experiment_templates",
                "list_experiments"}
    assert expected <= names


def test_mcp_tool_call_end_to_end():
    from whoop_lab.server import mcp

    res = asyncio.run(mcp.call_tool("ramadan_report", {"year": 2026}))
    text = str(res)
    assert "bulgular" in text


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += max(0.0, s)


def _mock_api(data, clock, sent, limit_429_after=None):
    def handler(req: httpx.Request):
        sent.append(clock.t)
        recent = [t for t in sent if clock.t - t < 60]
        if limit_429_after is not None and len(recent) > limit_429_after:
            return httpx.Response(429, headers={"Retry-After": "30"})
        clock.t += 0.2  # her istek ~200 ms
        kind = {"/developer/v2/cycle": "cycle", "/developer/v2/recovery": "recovery",
                "/developer/v2/activity/sleep": "sleep", "/developer/v2/activity/workout": "workout"}.get(req.url.path)
        if kind is None:
            return httpx.Response(200, json={})
        recs = data[kind]
        page = int(req.url.params.get("nextToken", "0"))
        nxt = str(page + 1) if (page + 1) * 25 < len(recs) else None
        return httpx.Response(200, json={"records": recs[page * 25:(page + 1) * 25], "next_token": nxt})
    return handler


def test_two_year_sync_respects_rate_limit(monkeypatch):
    monkeypatch.delenv("WHOOP_LAB_DEMO")
    from whoop_lab import client, demo, store

    data = demo.generate(end=END, days=730)
    clock, sent = FakeClock(), []
    c = client.WhoopClient(token_provider=lambda: "T", sleep=clock.sleep, clock=clock.now)
    c._http = httpx.Client(base_url="https://api.prod.whoop.com/developer/v2",
                           transport=httpx.MockTransport(_mock_api(data, clock, sent, limit_429_after=100)))
    client.sync(client=c)
    assert c.requests_made > 100  # gerçekten limitin üstünde istek gerekiyordu
    worst = max(sum(1 for u in sent if t <= u < t + 60) for t in sent)
    assert worst <= 90
    assert store.count("recovery") == 730


def test_429_is_retried(monkeypatch):
    monkeypatch.delenv("WHOOP_LAB_DEMO")
    from whoop_lab import client

    clock, calls = FakeClock(), []

    def handler(req):
        calls.append(clock.t)
        if len(calls) < 3:
            return httpx.Response(429, headers={"Retry-After": "7"})
        return httpx.Response(200, json={"records": [], "next_token": None})

    c = client.WhoopClient(token_provider=lambda: "T", sleep=clock.sleep, clock=clock.now)
    c._http = httpx.Client(base_url="https://x/developer/v2", transport=httpx.MockTransport(handler))
    assert c.collection("cycle", dt.datetime(2026, 1, 1)) == []
    assert len(calls) == 3 and clock.t >= 14


def test_auto_sync_when_stale(monkeypatch):
    monkeypatch.delenv("WHOOP_LAB_DEMO")
    from whoop_lab import client, demo, server, store

    data = demo.generate(end=END, days=120)
    for k, v in data.items():
        store.upsert(k, v)
    calls = []
    monkeypatch.setattr(client, "sync", lambda *a, **k: calls.append(1) or {})

    store.set_meta("last_sync", dt.datetime.now(dt.timezone.utc).isoformat())
    assert "guncelleme_notu" not in server.trend_report(30) and calls == []

    old = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=3)
    store.set_meta("last_sync", old.isoformat())
    server.trend_report(30)
    assert calls == [1]

    def boom(*a, **k):
        raise RuntimeError("internet yok")
    monkeypatch.setattr(client, "sync", boom)
    res = server.trend_report(30)
    assert "internet yok" in res["guncelleme_notu"] and res["gun_sayisi"] == 30
