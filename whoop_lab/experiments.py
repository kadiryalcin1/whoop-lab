"""Kişisel Deney Laboratuvarı (N-of-1).

Tasarım: günler çiftler hâlinde rastgele atanır (her çiftte bir "müdahale"
bir "kontrol" akşamı). Böylece zaman trendi ve hafta içi/sonu etkisi dengelenir
ve analiz, randomizasyon testiyle tasarıma birebir uygun yapılır.
Uzun etkili müdahaleler (ör. takviye) için `block_days` > 1 ve `washout_days`.
"""

from __future__ import annotations

import datetime as dt
import json
import random

import numpy as np

from . import daily, stats, store

TEMPLATES = {
    "kafein": {
        "name": "Öğleden sonra kafein yok",
        "intervention": "Saat 14:00'ten sonra kahve/çay/enerji içeceği YOK",
        "control": "Kafeini normal alışkanlığınla tüket",
        "metric": "hrv",
        "secondary": ["sleep_eff", "deep_h", "recovery"],
    },
    "alkol": {
        "name": "Alkolsüz akşamlar",
        "intervention": "Akşam hiç alkol yok",
        "control": "Normal alışkanlık (içiyorsan iç)",
        "metric": "hrv",
        "secondary": ["rhr", "recovery", "deep_h"],
    },
    "ekran": {
        "name": "Yatmadan 1 saat önce ekran yok",
        "intervention": "Yatıştan 60 dk önce telefon/bilgisayar/TV kapalı",
        "control": "Normal ekran kullanımı",
        "metric": "sleep_eff",
        "secondary": ["hrv", "deep_h", "rem_h", "bedtime"],
    },
    "aksam_antrenmani": {
        "name": "Akşam 19:00 sonrası antrenman yok",
        "intervention": "Antrenmanı 19:00'dan önce bitir (ya da o gün yapma)",
        "control": "Antrenman saatini serbest bırak",
        "metric": "hrv",
        "secondary": ["rhr", "sleep_eff", "deep_h"],
    },
    "yatis_saati": {
        "name": "23:00'ten önce yatağa",
        "intervention": "23:00'ten önce ışıklar kapalı",
        "control": "İstediğin saatte yat",
        "metric": "recovery",
        "secondary": ["hrv", "sleep_h", "sleep_perf"],
    },
    "aksam_yemegi": {
        "name": "Yatmadan 3 saat önce yemek bitsin",
        "intervention": "Son öğün yatıştan en az 3 saat önce",
        "control": "Normal yemek saatleri",
        "metric": "rhr",
        "secondary": ["hrv", "deep_h", "sleep_eff"],
    },
    "soguk_dus": {
        "name": "Akşam soğuk duş",
        "intervention": "Akşam 2-3 dk soğuk duş",
        "control": "Normal duş",
        "metric": "hrv",
        "secondary": ["sleep_eff", "deep_h"],
    },
    "magnezyum": {
        "name": "Magnezyum takviyesi (haftalık bloklar)",
        "intervention": "Akşam magnezyum (doktoruna danıştığın dozda)",
        "control": "Takviye yok",
        "metric": "hrv",
        "secondary": ["deep_h", "sleep_eff", "rhr"],
        "block_days": 7,
        "washout_days": 2,
        "days": 56,
    },
}


def _save(exp: dict) -> dict:
    with store.connect() as c:
        if exp.get("id"):
            c.execute("UPDATE experiments SET json=? WHERE id=?", (json.dumps(exp), exp["id"]))
        else:
            cur = c.execute("INSERT INTO experiments(json) VALUES (?)", (json.dumps(exp),))
            exp["id"] = cur.lastrowid
            c.execute("UPDATE experiments SET json=? WHERE id=?", (json.dumps(exp), exp["id"]))
    return exp


def get(exp_id: int) -> dict:
    with store.connect() as c:
        row = c.execute("SELECT json FROM experiments WHERE id=?", (exp_id,)).fetchone()
    if not row:
        raise ValueError(f"{exp_id} numaralı deney yok.")
    return json.loads(row[0])


def all_experiments() -> list[dict]:
    with store.connect() as c:
        return [json.loads(r[0]) for r in c.execute("SELECT json FROM experiments ORDER BY id")]


def make_schedule(start: dt.date, days: int, block_days: int, seed: int) -> list[dict]:
    rng = random.Random(seed)
    sched = []
    n_blocks = max(2, days // block_days)
    if n_blocks % 2:
        n_blocks += 1
    for pair in range(n_blocks // 2):
        order = ["A", "B"] if rng.random() < 0.5 else ["B", "A"]
        for k, arm in enumerate(order):
            block = pair * 2 + k
            for j in range(block_days):
                d = start + dt.timedelta(days=block * block_days + j)
                sched.append({"date": d.isoformat(), "arm": arm, "pair": pair, "day_in_block": j})
    return sched


def create(
    name: str | None = None,
    intervention: str | None = None,
    control: str | None = None,
    metric: str | None = None,
    secondary: list[str] | None = None,
    days: int | None = None,
    start_date: str | None = None,
    template: str | None = None,
    block_days: int | None = None,
    washout_days: int | None = None,
    seed: int | None = None,
) -> dict:
    base = dict(TEMPLATES.get(template, {})) if template else {}
    if template and not base:
        raise ValueError(f"Bilinmeyen şablon: {template}. Seçenekler: {', '.join(TEMPLATES)}")
    exp = {
        "name": name or base.get("name"),
        "intervention": intervention or base.get("intervention"),
        "control": control or base.get("control", "Normal alışkanlık"),
        "metric": metric or base.get("metric", "hrv"),
        "secondary": secondary if secondary is not None else base.get("secondary", ["recovery", "sleep_eff"]),
        "block_days": block_days or base.get("block_days", 1),
        "washout_days": washout_days if washout_days is not None else base.get("washout_days", 0),
        "template": template,
        "created": dt.date.today().isoformat(),
        "status": "aktif",
    }
    if not exp["name"] or not exp["intervention"]:
        raise ValueError("Deney için en azından bir isim ve müdahale tarifi gerekli (ya da bir şablon seç).")
    for m in [exp["metric"], *exp["secondary"]]:
        if m not in daily.METRICS:
            raise ValueError(f"Bilinmeyen metrik: {m}. Seçenekler: {', '.join(daily.METRICS)}")
    start = dt.date.fromisoformat(start_date) if start_date else dt.date.today()
    total = days or base.get("days", 28)
    exp["seed"] = seed if seed is not None else random.randrange(1_000_000)
    exp["schedule"] = make_schedule(start, total, exp["block_days"], exp["seed"])
    exp["start"] = exp["schedule"][0]["date"]
    exp["end"] = exp["schedule"][-1]["date"]
    return _save(exp)


def tonight(date: str | None = None) -> list[dict]:
    date = date or dt.date.today().isoformat()
    out = []
    for e in all_experiments():
        if e.get("status") != "aktif":
            continue
        for s in e["schedule"]:
            if s["date"] == date:
                out.append(
                    {
                        "deney_id": e["id"],
                        "deney": e["name"],
                        "tarih": date,
                        "bu_aksam": e["intervention"] if s["arm"] == "A" else e["control"],
                        "grup": "MÜDAHALE" if s["arm"] == "A" else "KONTROL",
                        "kalan_gun": sum(1 for x in e["schedule"] if x["date"] > date),
                    }
                )
    return out


def log(exp_id: int, date: str, done: bool, note: str | None = None) -> dict:
    """`done`: o akşam atanan kola (müdahale ya da kontrol) uyuldu mu?"""
    get(exp_id)
    with store.connect() as c:
        c.execute(
            "INSERT OR REPLACE INTO experiment_logs(experiment_id,date,done,note) VALUES (?,?,?,?)",
            (exp_id, date, int(done), note),
        )
    return {"kaydedildi": True, "deney_id": exp_id, "tarih": date, "uyuldu": done}


def _logs(exp_id: int) -> dict[str, bool]:
    with store.connect() as c:
        return {
            d: bool(v)
            for d, v in c.execute("SELECT date, done FROM experiment_logs WHERE experiment_id=?", (exp_id,))
        }


def analyze(exp_id: int, rows: list[dict] | None = None) -> dict:
    exp = get(exp_id)
    rows = rows if rows is not None else daily.build()
    by_date = daily.index(rows)
    logs = _logs(exp_id)

    data = []
    for s in exp["schedule"]:
        if s["day_in_block"] < exp.get("washout_days", 0):
            continue
        if logs.get(s["date"]) is False:  # uyulmayan günler dışarıda (per-protocol)
            continue
        out = daily.night_outcome(by_date, s["date"])
        same_day = by_date.get(s["date"], {})
        if not out:
            continue
        data.append((s, out, same_day))

    result = {
        "deney": exp["name"],
        "mudahale": exp["intervention"],
        "kontrol": exp["control"],
        "tarih_araligi": [exp["start"], exp["end"]],
        "analize_giren_gece": len(data),
        "uyulmayan_gun": sum(1 for v in logs.values() if not v),
        "sonuclar": {},
    }
    if len(data) < 6:
        result["not"] = "Analiz için en az ~6 gece (her koldan 3) gerekli; deney sürüyor."
        return result

    weekday_rows = [d for d in data]
    for metric in [exp["metric"], *exp["secondary"]]:
        trip = [(s, o, sd) for s, o, sd in weekday_rows if o.get(metric) is not None]
        if len(trip) < 6:
            continue
        y = np.array([o[metric] for _, o, _ in trip], float)
        treat = np.array([1.0 if s["arm"] == "A" else 0.0 for s, _, _ in trip])
        if treat.min() == treat.max():
            continue
        pairs = np.array([s["pair"] for s, _, _ in trip])
        strain = np.array([sd.get("day_strain") if sd.get("day_strain") is not None else np.nan for _, _, sd in trip])
        strain = np.where(np.isnan(strain), np.nanmean(strain) if not np.all(np.isnan(strain)) else 0, strain)
        weekend = np.array([1.0 if dt.date.fromisoformat(s["date"]).weekday() in (4, 5) else 0.0 for s, _, _ in trip])
        trend = np.arange(len(trip), dtype=float)
        eff = stats.treatment_effect(y, treat, [strain, weekend, trend], pairs=pairs)
        eff["metrik"] = daily.METRICS.get(metric, metric)
        sd = float(np.std(y, ddof=1))
        if abs(eff["duzeltilmis_fark"]) > 0:
            eff["bu_etkiyi_netlestirmek_icin_tahmini_gun"] = stats.days_needed(sd, eff["duzeltilmis_fark"])
        result["sonuclar"][metric] = eff

    primary = result["sonuclar"].get(exp["metric"])
    if primary:
        result["ana_sonuc"] = (
            f"{primary['metrik']}: müdahale gecelerinden sonra ortalama {primary['duzeltilmis_fark']:+} "
            f"(%90 GA {primary['guven_araligi_90'][0]} … {primary['guven_araligi_90'][1]}, "
            f"p={primary['p_degeri']}). {primary['yorum']}"
        )
    result["uyari"] = (
        "Tek kişilik deney: sonuç senin vücuduna özgü. İkincil metrikler çoklu karşılaştırma "
        "içerdiği için daha temkinli yorumlanmalı. Tıbbi tavsiye değildir."
    )
    return result


def compare_dates(dates: list[str], metric: str = "hrv", rows: list[dict] | None = None) -> dict:
    """Geriye dönük (gözlemsel) karşılaştırma: verilen akşamlar vs diğer tüm akşamlar.
    Örn. WHOOP Journal'da alkol işaretlediğin tarihler."""
    if metric not in daily.METRICS:
        raise ValueError(f"Bilinmeyen metrik: {metric}")
    rows = rows if rows is not None else daily.build()
    by_date = daily.index(rows)
    marked = set(dates)
    lo, hi = min(dates), max(dates)
    trip = []
    for r in rows:
        d = r["date"]
        if not (lo <= d <= hi):
            continue
        out = daily.night_outcome(by_date, d)
        if out and out.get(metric) is not None:
            trip.append((d, out[metric], r.get("day_strain")))
    if sum(1 for d, *_ in trip if d in marked) < 3:
        return {"not": "İşaretli tarihlerin en az 3'ünün ertesi günü için veri gerekli."}
    y = np.array([t[1] for t in trip], float)
    treat = np.array([1.0 if t[0] in marked else 0.0 for t in trip])
    strain = np.array([t[2] if t[2] is not None else np.nan for t in trip], float)
    strain = np.where(np.isnan(strain), np.nanmean(strain), strain)
    weekend = np.array([1.0 if dt.date.fromisoformat(t[0]).weekday() in (4, 5) else 0.0 for t in trip])
    eff = stats.treatment_effect(y, treat, [strain, weekend])
    eff["metrik"] = daily.METRICS[metric]
    eff["uyari"] = (
        "Gözlemsel analiz: bu günler rastgele seçilmedi, başka farklar da olabilir. "
        "Nedensellik için create_experiment ile gerçek bir deney kur."
    )
    return eff
