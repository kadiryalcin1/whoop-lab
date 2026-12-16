"""Trend raporu, dış veri (takvim vb.) korelasyonu, hava durumu ve Ramazan modu."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict

import httpx
import numpy as np

from . import config, daily, stats

WEEKDAYS = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]


def _arr(rows, key):
    return np.array([r.get(key) if r.get(key) is not None else np.nan for r in rows], float)


# ---------------------------------------------------------------- trendler
def trend_report(days: int = 90, rows: list[dict] | None = None) -> dict:
    rows = rows if rows is not None else daily.build()
    if not rows:
        return {"not": "Veri yok; önce sync çalıştır."}
    end = dt.date.fromisoformat(rows[-1]["date"])
    window = daily.filter_range(rows, (end - dt.timedelta(days=days - 1)).isoformat())
    base60 = daily.filter_range(rows, (end - dt.timedelta(days=67)).isoformat(), (end - dt.timedelta(days=7)).isoformat())
    last7 = daily.filter_range(rows, (end - dt.timedelta(days=6)).isoformat())

    sapmalar = {}
    for m in ["hrv", "rhr", "resp_rate", "skin_temp", "recovery", "sleep_h", "sleep_eff", "day_strain"]:
        b, l = stats.clean(_arr(base60, m)), stats.clean(_arr(last7, m))
        if b.size >= 14 and l.size >= 3 and b.std(ddof=1) > 0:
            z = (l.mean() - b.mean()) / b.std(ddof=1)
            sapmalar[m] = {
                "son7_ort": round(float(l.mean()), 2),
                "baz60_ort": round(float(b.mean()), 2),
                "z": round(float(z), 2),
                "durum": "normal" if abs(z) < 1 else ("belirgin yüksek" if z > 0 else "belirgin düşük"),
            }

    uyarilar = []
    if sapmalar.get("rhr", {}).get("z", 0) > 1.2 and sapmalar.get("hrv", {}).get("z", 0) < -1:
        uyarilar.append("Son 7 günde dinlenme nabzı yükselmiş ve HRV düşmüş: yorgunluk/stres/hastalık başlangıcı olabilir. Dinlenmeye öncelik ver.")
    if sapmalar.get("resp_rate", {}).get("z", 0) > 1.5:
        uyarilar.append("Solunum hızı kişisel normalinin belirgin üzerinde. Devam ederse ve kendini iyi hissetmiyorsan bir sağlık profesyoneline danış.")
    if sapmalar.get("sleep_h", {}).get("z", 0) < -1:
        uyarilar.append("Son haftada uyku süren kişisel ortalamanın belirgin altında.")

    by_wd = defaultdict(list)
    for r in window:
        if r.get("recovery") is not None:
            by_wd[r["weekday"]].append(r["recovery"])
    haftanin_gunleri = {WEEKDAYS[k]: round(float(np.mean(v)), 1) for k, v in sorted(by_wd.items()) if len(v) >= 3}

    rec, prev = _arr(window, "recovery"), _arr(window, "prev_strain")
    slope = stats.adjusted_slope(rec, prev, [_arr(window, "sleep_h")])

    bed = stats.clean(_arr(window, "bedtime"))
    return {
        "aralik": [window[0]["date"], window[-1]["date"]],
        "gun_sayisi": len(window),
        "ozet": {m: stats.describe(_arr(window, m)) for m in ["recovery", "hrv", "rhr", "sleep_h", "day_strain"]},
        "son7_vs_kisisel_baz": sapmalar,
        "uyarilar": uyarilar,
        "haftanin_gunune_gore_recovery": haftanin_gunleri,
        "strain_recovery_iliskisi": (
            f"Uyku süresi sabit tutulduğunda, önceki gün +1 strain ertesi sabah recovery'de ortalama {slope:+.1f} puan."
            if slope is not None else None
        ),
        "yatis_saati_ort": _fmt_hour(float(bed.mean())) if bed.size else None,
        "yatis_saati_sapma_dk": round(float(bed.std(ddof=1) * 60)) if bed.size > 1 else None,
        "not": "Tıbbi tavsiye değildir.",
    }


def _fmt_hour(h: float) -> str:
    h = h % 24
    return f"{int(h):02d}:{int(round((h % 1) * 60)) % 60:02d}"


# ---------------------------------------------------------------- dış veri (takvim vb.)
def correlate_daily_values(values: dict[str, float], label: str = "dış değer", rows: list[dict] | None = None) -> dict:
    """Günlük bir değerin (ör. toplantı saati) o geceki uyku ve ertesi sabah üzerindeki etkisi."""
    rows = rows if rows is not None else daily.build()
    by_date = daily.index(rows)
    pairs = []
    for d, v in sorted(values.items()):
        out = daily.night_outcome(by_date, d)
        if out is not None and v is not None:
            pairs.append((d, float(v), out, by_date.get(d, {})))
    if len(pairs) < 10:
        return {"not": f"Yalnızca {len(pairs)} gün eşleşti; en az 10 gün gerekli."}

    x = np.array([p[1] for p in pairs])
    strain = np.array([p[3].get("day_strain") if p[3].get("day_strain") is not None else np.nan for p in pairs])
    res = {"etiket": label, "eslesen_gun": len(pairs), "metrikler": {}}
    q_lo, q_hi = np.percentile(x, [33, 67])
    for m in ["hrv", "recovery", "rhr", "sleep_h", "sleep_eff", "deep_h", "bedtime"]:
        y = np.array([p[2].get(m) if p[2].get(m) is not None else np.nan for p in pairs])
        c = stats.correlation(x, y)
        if c.get("rho") is None:
            continue
        hi = stats.clean(y[x >= q_hi])
        lo = stats.clean(y[x <= q_lo])
        c["yuksek_gunler_ort"] = round(float(hi.mean()), 2) if hi.size else None
        c["dusuk_gunler_ort"] = round(float(lo.mean()), 2) if lo.size else None
        sl = stats.adjusted_slope(y, x, [strain])
        c["birim_basina_etki_strain_duzeltilmis"] = round(sl, 2) if sl is not None else None
        c["metrik"] = daily.METRICS[m]
        res["metrikler"][m] = c
    res["aciklama"] = (
        f"'{label}' yüksek (üst üçte bir, ≥{q_hi:.1f}) ve düşük (alt üçte bir, ≤{q_lo:.1f}) günlerin "
        "ertesi sabahları karşılaştırıldı. Korelasyon nedensellik değildir."
    )
    return res


# ---------------------------------------------------------------- hava durumu
def _geocode(city: str) -> tuple[float, float, str]:
    r = httpx.get(
        "https://geocoding-api.open-meteo.com/v1/search",
        params={"name": city, "count": 1, "language": "tr"},
        headers={"User-Agent": config.USER_AGENT},
        timeout=20,
    )
    r.raise_for_status()
    res = (r.json().get("results") or [None])[0]
    if not res:
        raise ValueError(f"Şehir bulunamadı: {city}")
    return res["latitude"], res["longitude"], f"{res['name']}, {res.get('country', '')}"


def fetch_night_weather(lat: float, lon: float, start: str, end: str) -> dict[str, dict]:
    """Her gece (D akşamı 22:00 → D+1 07:00) için ortalama dış sıcaklık ve nem. Anahtar: D."""
    if config.demo_mode():
        from . import demo

        return demo.demo_weather(start, end)
    r = httpx.get(
        "https://archive-api.open-meteo.com/v1/archive",
        params={
            "latitude": lat, "longitude": lon, "start_date": start, "end_date": end,
            "hourly": "temperature_2m,relative_humidity_2m", "timezone": "auto",
        },
        headers={"User-Agent": config.USER_AGENT},
        timeout=60,
    )
    r.raise_for_status()
    h = r.json()["hourly"]
    nights: dict[str, dict] = defaultdict(lambda: {"t": [], "rh": []})
    for ts, t, rh in zip(h["time"], h["temperature_2m"], h["relative_humidity_2m"]):
        if t is None:
            continue
        when = dt.datetime.fromisoformat(ts)
        if when.hour >= 22:
            key = when.date()
        elif when.hour < 7:
            key = when.date() - dt.timedelta(days=1)
        else:
            continue
        nights[key.isoformat()]["t"].append(t)
        if rh is not None:
            nights[key.isoformat()]["rh"].append(rh)
    return {
        d: {"night_temp": round(float(np.mean(v["t"])), 1), "night_rh": round(float(np.mean(v["rh"])), 0) if v["rh"] else None}
        for d, v in nights.items() if len(v["t"]) >= 6
    }


def weather_sleep_analysis(
    city: str | None = None, latitude: float | None = None, longitude: float | None = None,
    days: int = 365, rows: list[dict] | None = None,
) -> dict:
    rows = rows if rows is not None else daily.build()
    if not rows:
        return {"not": "Veri yok."}
    place = "demo şehri"
    if not config.demo_mode():
        if latitude is None or longitude is None:
            if not city:
                raise ValueError("Şehir adı ya da enlem/boylam ver.")
            latitude, longitude, place = _geocode(city)
        else:
            place = f"{latitude:.2f}, {longitude:.2f}"
    end = dt.date.fromisoformat(rows[-1]["date"])
    # arşiv birkaç gün gecikmeli güncellenir
    end = min(end, dt.date.today() - dt.timedelta(days=6))
    start = end - dt.timedelta(days=days)
    weather = fetch_night_weather(latitude or 0, longitude or 0, start.isoformat(), end.isoformat())
    by_date = daily.index(rows)

    pts = []
    for d, w in weather.items():
        out = daily.night_outcome(by_date, d)
        if out:
            pts.append((w["night_temp"], w.get("night_rh"), out))
    if len(pts) < 20:
        return {"not": f"Yalnızca {len(pts)} gece eşleşti; en az 20 gerekli."}

    temp = np.array([p[0] for p in pts])
    rh = np.array([p[1] if p[1] is not None else np.nan for p in pts])
    edges = [-50, 10, 15, 18, 21, 24, 27, 60]
    labels = ["<10°C", "10-15°C", "15-18°C", "18-21°C", "21-24°C", "24-27°C", "≥27°C"]
    metrics = ["sleep_eff", "deep_pct", "deep_h", "rem_pct", "disturbances", "resp_rate", "hrv", "recovery"]
    bins = []
    for lo, hi, lab in zip(edges[:-1], edges[1:], labels):
        m = (temp >= lo) & (temp < hi)
        if m.sum() < 5:
            continue
        sel = [p[2] for p, keep in zip(pts, m) if keep]
        bins.append({"aralik": lab, "gece": int(m.sum()),
                     **{k: round(float(np.nanmean(_arr(sel, k))), 2) for k in metrics}})

    corr = {}
    for k in metrics:
        c = stats.correlation(temp, _arr([p[2] for p in pts], k))
        if c.get("rho") is not None:
            c["metrik"] = daily.METRICS.get(k, k)
            corr[k] = c
    rh_corr = stats.correlation(rh, _arr([p[2] for p in pts], "sleep_eff"))

    # en iyi uyku verimliliğinin görüldüğü sıcaklık aralığı
    best = max(bins, key=lambda b: b["sleep_eff"]) if bins else None
    return {
        "konum": place,
        "gece_sayisi": len(pts),
        "sicaklik_araliklarina_gore": bins,
        "sicaklik_korelasyonlari": corr,
        "nem_uyku_verimliligi": rh_corr,
        "en_iyi_aralik": best["aralik"] if best else None,
        "not": "Dış hava sıcaklığı kullanılıyor (22:00-07:00 ortalaması); oda sıcaklığın klimaya/ısıtmaya göre farklı olabilir.",
    }


# ---------------------------------------------------------------- Ramazan
# Türkiye (Diyanet) takvimine göre ilk ve son oruç günleri. 2027 tahminidir.
RAMADAN = {
    2023: ("2023-03-23", "2023-04-20"),
    2024: ("2024-03-11", "2024-04-09"),
    2025: ("2025-03-01", "2025-03-29"),
    2026: ("2026-02-19", "2026-03-19"),
    2027: ("2027-02-08", "2027-03-08"),
}

RAMADAN_METRICS = [
    "recovery", "hrv", "rhr", "resp_rate", "sleep_h", "total_sleep_h", "sleep_episodes",
    "deep_h", "rem_h", "sleep_eff", "disturbances", "bedtime", "wake_time", "day_strain", "workout_min",
]


def ramadan_report(year: int | None = None, start: str | None = None, end: str | None = None,
                   rows: list[dict] | None = None) -> dict:
    rows = rows if rows is not None else daily.build()
    if not start or not end:
        if year is None:
            today = dt.date.today()
            year = max(y for y, (s, _) in RAMADAN.items() if dt.date.fromisoformat(s) <= today)
        if year not in RAMADAN:
            raise ValueError(f"{year} için tarih yok; start/end ver.")
        start, end = RAMADAN[year]
    s, e = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    # uyanış günü bazında: Ramazan'ın ilk sahuru s günü sabahıdır
    periods = {
        "once": daily.filter_range(rows, (s - dt.timedelta(days=28)).isoformat(), (s - dt.timedelta(days=1)).isoformat()),
        "ramazan": daily.filter_range(rows, s.isoformat(), e.isoformat()),
        "sonra": daily.filter_range(rows, (e + dt.timedelta(days=5)).isoformat(), (e + dt.timedelta(days=32)).isoformat()),
    }
    if len(periods["ramazan"]) < 7:
        return {"not": f"{start} – {end} arası için yeterli veri yok ({len(periods['ramazan'])} gün)."}

    karsilastirma = {}
    for m in RAMADAN_METRICS:
        vals = {k: stats.clean(_arr(v, m)) for k, v in periods.items()}
        if vals["once"].size < 5 or vals["ramazan"].size < 5:
            continue
        entry = {k: round(float(v.mean()), 2) if v.size else None for k, v in vals.items()}
        entry["degisim"] = round(entry["ramazan"] - entry["once"], 2)
        entry["metrik"] = daily.METRICS.get(m, "Gecelik uyku parçası sayısı" if m == "sleep_episodes" else m)
        if m in ("bedtime", "wake_time"):
            for k in ("once", "ramazan", "sonra"):
                if entry[k] is not None:
                    entry[k + "_saat"] = _fmt_hour(entry[k])
        karsilastirma[m] = entry

    weeks = []
    for w in range(5):
        seg = daily.filter_range(periods["ramazan"], (s + dt.timedelta(days=7 * w)).isoformat(),
                                 min(e, s + dt.timedelta(days=7 * w + 6)).isoformat())
        if len(seg) >= 3:
            weeks.append({"hafta": w + 1, "gun": len(seg),
                          **{m: round(float(np.nanmean(_arr(seg, m))), 1) for m in ("hrv", "rhr", "recovery", "total_sleep_h")}})

    split = [r for r in periods["ramazan"] if r.get("sleep_episodes", 1) >= 2]
    bulgular = []
    c = karsilastirma
    if "hrv" in c:
        bulgular.append(f"HRV Ramazan'da ortalama {c['hrv']['degisim']:+.1f} ms değişti ({c['hrv']['once']} → {c['hrv']['ramazan']}).")
    if "rhr" in c:
        bulgular.append(f"Dinlenme nabzı {c['rhr']['degisim']:+.1f} bpm.")
    if "total_sleep_h" in c:
        bulgular.append(f"Toplam uyku (şekerlemeler dahil) {c['total_sleep_h']['degisim']*60:+.0f} dk/gün.")
    if len(weeks) >= 3:
        d = weeks[-1]["hrv"] - weeks[0]["hrv"]
        bulgular.append(
            f"Adaptasyon: 1. haftadan {weeks[-1]['hafta']}. haftaya HRV {d:+.1f} ms "
            + ("(vücut alıştıkça toparlanmış)." if d > 1 else "(belirgin bir alışma görünmüyor).")
        )
    bulgular.append(f"Ramazan günlerinin %{100*len(split)/len(periods['ramazan']):.0f}'inde uyku sahur yüzünden en az iki parçaya bölünmüş.")
    if "sonra" in c.get("hrv", {}) and c["hrv"].get("sonra") is not None:
        bulgular.append(f"Bayramdan sonraki 4 haftada HRV {c['hrv']['sonra']} ms (Ramazan öncesi: {c['hrv']['once']}).")

    return {
        "ramazan": [start, end],
        "gun_sayilari": {k: len(v) for k, v in periods.items()},
        "bulgular": bulgular,
        "karsilastirma": karsilastirma,
        "haftalik_seyir": weeks,
        "not": "Önce = Ramazan'dan önceki 28 gün; Sonra = bayramdan sonraki ~4 hafta. Tıbbi tavsiye değildir.",
    }
